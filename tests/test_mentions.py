"""@https://... and @Name mentions (attachments.mentions). Offline."""
import os

from vesper import attachments as att
from vesper import tui
from vesper import webtools as web
from vesper.workspace import Workspace


def project(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "parse.py").write_text(
        "LIMIT = 10\n\n\nclass Parser:\n    def run(self, x):\n        return x\n\n    def other(self):\n        pass\n\n\n"
        "def parse(text):\n    '''Split it.'''\n    return text.split()\n\n\ndef after():\n    pass\n")
    (root / "src" / "app.ts").write_text(
        "export async function loadUser(id: string) {\n  const r = await fetch(id)\n  return r\n}\n\nconst other = 1\n")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "dep.js").write_text("function parse() {}\n")  # ignored folder
    return Workspace(root)


def test_definitions_are_found_across_languages(tmp_path):
    ws = project(tmp_path)
    [(path, line, code)] = att.find_symbol(ws, "parse")
    assert (path, line) == ("src/parse.py", 12) and code == "def parse(text):\n    '''Split it.'''\n    return text.split()"
    [(_, _, code)] = att.find_symbol(ws, "loadUser")
    assert code.startswith("export async function loadUser") and code.endswith("}")
    [(_, line, code)] = att.find_symbol(ws, "Parser.run")
    assert line == 5 and code == "    def run(self, x):\n        return x"
    assert att.find_symbol(ws, "LIMIT")[0][1] == 1
    assert att.find_symbol(ws, "Nothing") == [] and att.find_symbol(ws, "Other.run") == []


def test_mentions_attach_pages_and_code_and_leave_people_alone(tmp_path, monkeypatch):
    ws = project(tmp_path)
    monkeypatch.setattr(web, "_get", lambda url, headers=None, data=None: ("text/html", "<p>Docs page</p>"))
    out = att.mentions(ws, "Read @https://example.com/docs. Then fix @parse, ask @alice, see @src/parse.py")
    assert out.names == ["https://example.com/docs", "parse (src/parse.py:12)"]
    assert '<page url="https://example.com/docs">\nDocs page\n</page>' in out.blocks[0]
    assert out.blocks[1].startswith('<code path="src/parse.py" line="12" symbol="parse">')

    def down(url, headers=None, data=None):
        raise web.WebError("Could not reach it")

    monkeypatch.setattr(web, "_get", down)
    assert att.mentions(ws, "@https://example.com/x").problems == ["https://example.com/x: Could not reach it"]


def test_the_terminal_attaches_mentions_with_paths(tmp_path, monkeypatch):
    ws = project(tmp_path)
    printed = []
    console = type("C", (), {"print": lambda self, t: printed.append(t.plain)})()
    text, images = tui.attach_mentions(ws, "compare @src/parse.py with @loadUser", console)
    assert '<file path="src/parse.py">' in text and 'symbol="loadUser"' in text and images == []
    assert any("loadUser (src/app.ts:1)" in p for p in printed)
    assert tui.attach_mentions(ws, "hello @bob", console) == ("hello @bob", [])


def test_paths_named_in_a_message_are_found_the_same_way_everywhere(tmp_path):
    ws = project(tmp_path)
    (ws.root / "my notes.md").write_text("n")
    (ws.root / "app" / "[slug]").mkdir(parents=True)
    (ws.root / "app" / "[slug]" / "page.tsx").write_text("p")
    text = 'see @src/parse.py, @"my notes.md" and @"app/[slug]/page.tsx". Ask @bob, not me@src/app.ts or @types/node or "@/components/x"'
    assert att.named_paths(ws, text) == ["src/parse.py", "my notes.md", "app/[slug]/page.tsx"]
    # Prose with an @ must not send the names in the home folder or on the whole disk to a model.
    assert att.named_paths(ws, "the `@/` alias, git log HEAD @~ and @~/ and @../ and @../.. and @./") == ["./"]
    assert att.named_paths(ws, "@" + "x" * 5000) == []  # no file name is that long


def test_the_app_attaches_a_file_named_with_at(tmp_path):
    from vesper.server import Engine

    ws = project(tmp_path)
    text, _, shown = Engine._attach(ws, "compare @src/parse.py and @src/app.ts with @loadUser, ask @bob", [str(ws.root / "src" / "parse.py")], [])
    assert text.count('<file path="src/parse.py">') == 1  # picked with + and named: attached once
    assert shown["names"] == ["src/parse.py", "src/app.ts", "loadUser (src/app.ts:1)"] and shown["problems"] == []


def test_a_path_that_cannot_be_read_does_not_stop_the_message(tmp_path):
    from vesper.server import Engine

    ws = project(tmp_path)
    ws.confined = True
    text, _, shown = Engine._attach(ws, "see @src/app.ts", ["/etc/hosts"], [])
    assert shown["names"] == ["src/app.ts"] and [p.split(":")[0] for p in shown["problems"]] == ["/etc/hosts"]


def test_the_list_of_files_is_made_once_while_typing(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    ws, walks, walk = project(tmp_path), [], Workspace._walk
    monkeypatch.setattr(Workspace, "_walk", lambda self, start, budget: (budget[0] == att.INDEX_FILES and walks.append(1)) or walk(self, start, budget))
    with ThreadPoolExecutor(4) as pool:
        assert all(r[0] == "src/parse.py" for r in pool.map(lambda q: names(ws, q), ("p", "pa", "par", "pars")))
    assert len(walks) == 1


def names(ws, query):
    return [f["path"] for f in att.suggest(ws, query) if "at" not in f]


def test_suggestions_find_files_anywhere_in_the_project(tmp_path):
    ws = project(tmp_path)
    (ws.root / "docs").mkdir()
    (ws.root / "docs" / "how to parse.md").write_text("x")
    (ws.root / ".env").write_text("K=1")
    assert names(ws, "") == ["docs/", "src/"]  # what is at the top; hidden and ignored entries stay out
    assert names(ws, "parse") == ["src/parse.py", "docs/how to parse.md"]  # the name starts with it, then contains it
    assert names(ws, "PARSE.PY") == ["src/parse.py"]
    assert names(ws, "s/app") == ["src/app.ts"]
    assert names(ws, "srcapp") == ["src/app.ts"]  # letters in order
    assert names(ws, "sr")[0] == "src/"
    assert names(ws, "dep.js") == [] and names(ws, "zzz") == []
    assert names(ws, "src/") == ["src/app.ts", "src/parse.py"]
    assert names(ws, ".e") == [".env"]
    [found] = att.suggest(ws, "how to")
    assert found == {"path": "docs/how to parse.md", "folder": False, "mention": '@"docs/how to parse.md"'}


def test_a_definition_comes_before_the_files(tmp_path):
    ws = project(tmp_path)
    assert att.suggest(ws, "parse")[:2] == [
        {"path": "parse", "folder": False, "mention": "@parse", "at": "src/parse.py:12"},
        {"path": "src/parse.py", "folder": False, "mention": "@src/parse.py"}]
    assert att.suggest(ws, "Parser.run")[0]["at"] == "src/parse.py:5"
    assert "at" not in att.suggest(ws, "pars")[0]


def test_a_suggested_mention_is_read_back_as_that_path(tmp_path, monkeypatch):
    monkeypatch.setattr(att, "INDEX_S", -1)  # the files are made one by one, within one tick of the clock on Windows
    ws = project(tmp_path)
    for name in ("a b.txt", "[id].tsx", "it's.txt", "plain-1.2+x.txt", "naïve.md", *(["end."] if os.name == "posix" else [])):
        (ws.root / name).write_text("x")
        [found] = [f for f in att.suggest(ws, name) if f["path"] == name]
        assert att.named_paths(ws, f"look at {found['mention']} please") == [name]


def test_the_terminal_completes_a_file_from_anywhere_in_the_project(tmp_path):
    from types import SimpleNamespace

    ws = project(tmp_path)
    (ws.root / "my notes.md").write_text("x")
    name, done = tui.App._complete_mention(SimpleNamespace(workspace=ws), "parse")
    assert (name.text, name.display_meta_text) == ("parse", "src/parse.py:12")
    assert (done.text, done.start_position, done.display_text) == ("src/parse.py", -5, "src/parse.py")
    [done] = tui.App._complete_mention(SimpleNamespace(workspace=ws), "my")
    assert done.text == '"my notes.md"'


def test_suggestions_outside_the_project_and_from_the_home_folder(tmp_path, monkeypatch):
    ws = project(tmp_path)
    (tmp_path / "other.txt").write_text("x")
    assert names(ws, "../o") == ["../other.txt"]
    assert names(ws, f"{tmp_path.as_posix()}/oth") == [f"{tmp_path.as_posix()}/other.txt"]
    assert names(ws, "/no/such/folder/") == [] and names(ws, "\0") == []
    # Started in the home folder, a search must not go through everything the user has.
    monkeypatch.setattr(att.Path, "home", staticmethod(lambda: ws.root))
    monkeypatch.setattr(Workspace, "_walk", lambda *a, **k: (_ for _ in ()).throw(AssertionError("walked the home folder")))
    assert names(ws, "sr") == ["src/"] and names(ws, "parse") == []
