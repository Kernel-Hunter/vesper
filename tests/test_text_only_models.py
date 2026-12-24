"""Pictures and models that cannot see: the answer goes on without them."""
import base64

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage

from vesper import fallback
from vesper.coder import Session
from vesper.workspace import Workspace

PICTURE = {"type": "image", "base64": base64.b64encode(b"\x89PNG" + b"0" * 40).decode(), "mime_type": "image/png", "id": "attachment:shot.png"}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status_code = status


def has_picture(messages) -> bool:
    return any(isinstance(m.content, list) and any(b.get("type") == "image" for b in m.content) for m in messages)


class Blind(GenericFakeChatModel):
    """Refuses every request with a picture, like a text-only model."""
    message: str = "This model does not support images."
    status: int = 400
    seen: list = []

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        self.seen.append(messages)
        if has_picture(messages):
            raise ApiError(self.status, self.message)
        return super()._generate(messages, *args, **kwargs)


def session(tmp_path, *replies, **model):
    llm = Blind(messages=iter(replies), disable_streaming=True, seen=[], **model)
    return Session(llm, Workspace(tmp_path, mode="yolo"), provider="colibri", model="m"), llm


@pytest.mark.parametrize("status, message", [
    (400, "this engine loaded no vision tower: the checkpoint declares one in its config but its weights are not in the "
          "container, so images cannot be served."),
    (400, "Invalid content type. image_url is only supported by certain models."),
    (400, "Failed to deserialize the JSON body: messages[1]: unknown variant `image_url`, expected `text`"),
    (400, "'messages.1' : for 'role:user' the following must be satisfied[('messages.1.content' : value must be a string)]"),
    (404, "No endpoints found that support image input"),
    (400, "Image input is not enabled for this model"),
    (400, "Model does not support images. Please use a model that does."),
    (500, "image input is not supported - hint: if this is unexpected, you may need to provide the mmproj"),
    (400, "registry.ollama.ai/library/qwen3:8b does not support multimodal inputs"),
])
def test_a_refused_picture_is_left_out_and_the_answer_goes_on(tmp_path, status, message):
    s, llm = session(tmp_path, AIMessage("I cannot see it."), AIMessage("Still here."), status=status, message=message)
    events = list(s.ask("what is this", images=[PICTURE]))
    assert s.history[-1].content == "I cannot see it."
    notices = [d["text"] for e, d in events if e == "notice"]
    assert len(notices) == 1 and "cannot see pictures" in notices[0]
    assert [has_picture(m) for m in llm.seen] == [True, False]
    assert "shot.png" in str(llm.seen[1][-1].content) and "cannot see" in str(llm.seen[1][-1].content)
    # The next picture is not even tried, and the user is told again, because it is a new picture.
    events = list(s.ask("and this", images=[PICTURE]))
    assert [has_picture(m) for m in llm.seen] == [True, False, False]
    assert sum(e == "notice" for e, _ in events) == 1


def test_a_screenshot_from_a_tool_does_not_end_the_answer(tmp_path):
    (tmp_path / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 40)
    look = AIMessage("", tool_calls=[{"name": "read_file", "args": {"path": "shot.png"}, "id": "c1"}])
    more = AIMessage("", tool_calls=[{"name": "list_files", "args": {}, "id": "c2"}])
    s, llm = session(tmp_path, look, more, AIMessage("Done."))
    events = list(s.ask("look at shot.png"))
    assert s.history[-1].content == "Done."
    assert [has_picture(m) for m in llm.seen] == [False, True, False, False]
    assert sum(e == "notice" for e, _ in events) == 1


def test_another_model_gets_the_picture(tmp_path):
    s, llm = session(tmp_path, AIMessage("No."), AIMessage("A cat."))
    list(s.ask("what is this", images=[PICTURE]))
    s.model, llm.message = "other", "unused"
    llm.seen.clear()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Blind, "_generate", lambda self, m, *a, **k: (self.seen.append(m), GenericFakeChatModel._generate(self, m, *a, **k))[1])
        list(s.ask("and now", images=[PICTURE]))
    assert has_picture(llm.seen[0])


@pytest.mark.parametrize("room", [None, 30_000])
def test_a_model_that_takes_over_gets_the_picture_back(tmp_path, monkeypatch, room):
    class Busy(Blind):
        def _generate(self, messages, *args, **kwargs):
            if has_picture(messages):
                return super()._generate(messages, *args, **kwargs)
            self.seen.append(messages)
            raise ApiError(429, "Rate limit exceeded")

    seen = []

    class Sees(Blind):
        def _generate(self, messages, *args, **kwargs):
            seen.append(messages)
            return GenericFakeChatModel._generate(self, messages, *args, **kwargs)

    s = Session(Busy(messages=iter([]), disable_streaming=True, seen=[]), Workspace(tmp_path), provider="colibri", model="blind")

    def switch(exc, show=None):
        s._llm, s._agent, s.model = Sees(messages=iter([AIMessage("A cat.")]), disable_streaming=True), None, "sees"
        if room:
            monkeypatch.setattr(s, "_budget", lambda: room)
        return True

    monkeypatch.setattr(s, "_switch_after", switch)
    s.history = [m for _ in range(6) for m in (HumanMessage("q" * 9000), AIMessage("a" * 100))]
    list(s.ask("what is this", images=[PICTURE]))
    assert s.history[-1].content == "A cat." and has_picture(seen[0])
    if room:
        assert sum(len(str(m.content)) for m in seen[0] if not has_picture([m]) and m.type != "system") <= room


@pytest.mark.parametrize("message", ["image exceeds 5 MB maximum: 6291456 bytes", "Could not process image", "Invalid image format: not a PNG",
                                     "Image format not supported", "image type image/webp is not supported", "Unsupported image media type",
                                     "Images larger than 2048 pixels are not supported", "Animated images are not supported", "image/svg+xml is not supported",
                                     "The image is too large for this model and is not supported",
                                     "Only 1 image per request is supported; more images are not supported",
                                     "This model's maximum context length is 8192 tokens", "Provider returned error"])
def test_other_refusals_are_not_mistaken_for_it(tmp_path, message):
    assert not fallback.no_pictures(ApiError(400, message))
    s, _ = session(tmp_path, AIMessage("x"), message=message)
    with pytest.raises(ApiError):
        list(s.ask("what is this", images=[PICTURE]))


def test_a_refusal_without_a_picture_is_an_error(tmp_path):
    class Refuses(Blind):
        def _generate(self, messages, *args, **kwargs):
            raise ApiError(400, "This model does not support images.")

    s = Session(Refuses(messages=iter([]), disable_streaming=True), Workspace(tmp_path), provider="colibri", model="m")
    with pytest.raises(ApiError):
        list(s.ask("hello"))


@pytest.mark.parametrize("message", ["mistral-large-latest does not support image input", "qwen-7b is not a multimodal model",
                                     "At most 0 image(s) may be provided in one request."])
def test_refusals_that_name_the_model_or_allow_no_pictures_at_all(message):
    assert fallback.no_pictures(ApiError(400, message))
