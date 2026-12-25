[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | [Português (Brasil)](README.pt-BR.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | **العربية**

<div align="center">

<img src="packaging/icon.png" alt="Vesper" width="112">

# Vesper

**وكيل برمجة بالذكاء الاصطناعي لطرفيتك، مع تطبيق لسطح المكتب.**

يقرأ Vesper الملفات ويبحث فيها ويعدّلها، وينفّذ الأوامر عندما تسمح له، وينتقل بين المجلدات والمشاريع عندما تطلب منه ذلك. يستطيع أن يضع خطة قبل أن يتصرف، ويحتفظ بقائمة مهام في الأعمال الطويلة، ويمكنه التراجع عن تعديلاته. تُحفظ كل محادثة، فيمكنك استئنافها لاحقًا ومعرفة ما فعله الوكيل بالضبط. يعمل مع 17 مزوّدًا للنماذج، ومع النماذج المحلية عبر Ollama أيضًا.

[![tests](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml/badge.svg)](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/Kernel-Hunter/vesper?color=8b7cff)](https://github.com/Kernel-Hunter/vesper/releases/latest)
[![license: MIT](https://img.shields.io/badge/license-MIT-2dd4bf)](LICENSE)
![platforms](https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-555)

<img src="docs/images/demo.gif" alt="The desktop app: two tests fail, Vesper runs them, reads the code, shows two one-line edits and waits for Allow, runs the tests again, then the change is reviewed and committed on a new branch" width="880">

</div>

> ترجمة مختصرة. النسخة الإنجليزية [README.md](README.md) + [docs](docs/README.md) هي النسخة الكاملة والمرجعية. المشروع في مرحلة beta.

## التثبيت

على macOS وLinux:

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash
```

على Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

بذلك يصبح الأمر `vesper` متاحًا لديك. يثبّت السكربت أداة [uv](https://docs.astral.sh/uv/) إن لم تكن موجودة، وتأتي uv بنسختها الخاصة من Python، فلا يلزم إعداد شيء آخر. ولا حاجة إلى صلاحيات المسؤول.

لتثبيت تطبيق سطح المكتب مع الأمر (Mac بمعالج Apple Silicon، وLinux بمعمارية x86_64، وWindows):

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash -s -- --app
```

```powershell
$env:VESPER_APP = '1'; irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

يُفحص ملف تنزيل التطبيق مقابل `SHA256SUMS.txt` الخاص بالإصدار قبل تثبيت أي شيء.

باستخدام pip أو uv، إن كنت تفضّل إدارة Python بنفسك (الإصدار 3.11 أو أحدث):

```bash
uv tool install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
# or
pip install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
```

لإزالة الأمر: `uv tool uninstall vesper-agent`.

### التحديثات

يبحث Vesper عن إصدار جديد مرة في اليوم ويحدّث نفسه، مثل معظم التطبيقات. ينبّهك تطبيق الطرفية عند صدور إصدار جديد ويثبّته عند الخروج، فيعمل التشغيل التالي بالإصدار الجديد؛ ويثبّته الأمر `vesper update` (أو `/update` داخل الجلسة) فورًا. ينزّل تطبيق سطح المكتب النسخة الجديدة، ويفحصها مقابل `SHA256SUMS.txt` الخاص بالإصدار، ويضعها مكان القديمة عند الخروج، أو فورًا بالضغط على **Restart now**. يمكنك إيقاف ذلك بالأمر `/update auto off` أو من Settings → Updates، وسيظل يخبرك عند صدور إصدار جديد. اضبط `VESPER_NO_UPDATE_CHECK=1` لتخطّي الفحص كليًا. النسخ المثبّتة عبر pip أو من مستودع مستنسخ لا تُمسّ: حدّثها بالطريقة نفسها التي ثبّتها بها.

## بداية سريعة

```bash
cd ~/projects/my-app
vesper
```

يسألك التشغيل الأول عن النموذج الذي تريد استخدامه، وعن API key الخاص بك إن كان المزوّد سحابيًا (يُكتب مخفيًا ويُحفظ على حاسوبك فقط). ثم صِف ما تريده:

```text
❯ explain how this project is organized
❯ the login test fails, find out why and fix it
❯ summarize the PDFs in ./papers
❯ add a --verbose flag to cli.py and update the README
❯ go to ~/projects/api and run its tests
```

ينظر Vesper حوله قبل أن يجيب: يسرد المجلدات ويقرأ الملفات ويبحث في الشيفرة، ويسألك قبل أن يغيّر ملفًا أو ينفّذ أمرًا. يبدأ في المجلد الذي شغّلته منه ويمكنه مغادرته: تعمل المسارات المطلقة و`~`، وينقل `/cd ../api` الجلسة كلها إلى هناك.

| داخل الجلسة | |
|---|---|
| `@path` | إرفاق ملف أو مجلد أو صورة برسالتك |
| `@https://...` | إرفاق صفحة ويب كنص |
| `!command` | تنفيذ أمر shell بنفسك |
| `/cd folder` | الانتقال إلى مجلد أو مشروع آخر |
| `/new` | بدء محادثة جديدة (تُحفظ القديمة) |
| `/resume`, `/sessions` | العودة إلى محادثة سابقة، أو عرض قائمتها |
| `/logs` | ما فعله الوكيل في هذه المحادثة |
| `/export` | حفظ المحادثة كملف Markdown في المجلد الحالي |
| `/status` | النموذج والمجلد ومعرّف الجلسة والـ tokens المستخدمة ومقدار امتلاء السياق |
| `/plan` | تشغيل وضع الخطة أو إيقافه: يقرأ Vesper ويقترح خطة، ويعمل بعد موافقتك |
| `/undo` | إعادة الملفات إلى ما كانت عليه قبل آخر تغييرات Vesper |
| `/compact` | استبدال الجزء الأقدم من المحادثة بملخص لتحرير السياق |
| `/model`, `/key` | تبديل المزوّد والنموذج، وضبط API key |
| `/mode` أو `Shift+Tab` | التنقل بين `ask` و`auto-edit` و`yolo` و`plan` |
| `/help`, `/exit` | المساعدة، الخروج |
| `Ctrl+C` | إيقاف الإجابة وأي أمر بدأته |

يطبع الوضع المنفرد الإجابة ثم ينتهي، وهذا مفيد في السكربتات:

```bash
vesper "list the TODO comments in src/ with file and line"
git diff | vesper "write a commit message for this diff"
vesper -C ~/notes --model ollama/llama3.2 "what did I write about the budget?"
```

في هذا الوضع لا أحد يستطيع الرد على طلب الموافقة، لذلك يرفض وضع `ask` التعديلات والأوامر. أضف `--mode auto-edit` أو `--mode yolo` عندما تريدها.

### الخطة والمهام والتراجع

للتغيير الذي تريد مراجعته أولًا، شغّل وضع الخطة بالأمر `/plan` (أو `Shift+Tab`). يظل Vesper قادرًا على القراءة والبحث وتنفيذ أوامر القراءة فقط مثل `git status`، لكنه يرفض كل تعديل وكل أمر آخر. يجيب بخطة مرقّمة ويسأل `Carry out this plan?`. إن وافقت يعود إلى الوضع الذي كان فيه وينفّذ العمل.

في العمل ذي الخطوات المتعددة يحتفظ Vesper بقائمة مهام ويحدّثها أثناء التقدم.

قبل أن يغيّر Vesper ملفًا يحتفظ بنسخة من محتواه القديم. يعيد `/undo` كل ملف لمسته آخر جولة تعديلات، بما فيها الملفات التي أنشأها. التراجع يشمل الملفات، لذا فالأمر الذي نفّذه الوكيل (مثل `git commit` أو ترحيل قاعدة بيانات) يبقى كما هو.

### الاختبارات وlint بعد كل تعديل

أعطِ المشروع أمر فحص (مثل `/check pytest -q`) وسينفّذه Vesper في كل مرة ينهي فيها تغييرًا. إن فشل الفحص تعود مخرجاته إلى الوكيل، فيصلح السبب ويحاول مجددًا، حتى ثلاث مرات. يُحفظ الأمر لكل مجلد في `~/.vesper/config.json`، لذلك لا يستطيع مستودع مستنسخ أن يفرض أمرًا.

### خوادم MCP

يستخدم Vesper أدوات من خوادم [MCP](https://modelcontextprotocol.io): GitHub وقواعد البيانات والمتصفحات ومواقع التوثيق ومئات غيرها. اذكر خوادمك في `~/.vesper/mcp.json` (أو في Settings, Tools في تطبيق سطح المكتب). ويمكن للمشروع أن يأتي بخوادمه الخاصة في ملف `.mcp.json`. تشغّل خوادم المشروع برامج على حاسوبك، لذلك ينتظر كل منها موافقتك (`/mcp approve`). الأدوات التي يعلّمها الخادم للقراءة فقط تعمل بحرية، وتسأل البقية أولًا مثل الأوامر.

## الجلسات والسجلات

تُخزَّن كل محادثة في قاعدة بيانات SQLite في `~/.vesper/vesper.db`: الرسائل، فتستأنف الجلسة تمامًا من حيث توقفت، وسجل نشاط يضم كل prompt واستدعاء أداة ونتيجة وخطأ وعدد tokens.

```bash
vesper -c                 # continue the last conversation in this folder
vesper -r                 # pick a conversation from a list
vesper -r 3f9a2c          # resume one by id (the first characters are enough)
vesper sessions           # list saved conversations, newest first
vesper sessions rm 2      # delete one (a number from the list or an id)
vesper sessions rename 2 "auth refactor"
vesper sessions export    # the latest conversation as Markdown, in this folder
vesper sessions export 3f9a2c --html -o ~/Desktop   # as a web page
vesper logs               # what the agent did in the latest conversation
vesper logs 3f9a2c --full # the same, with tool arguments and output
vesper logs --json        # one JSON object per event, for scripts
```

تُحفظ كل خطوة بمجرد انتهائها، فإيقاف الإجابة أو انهيار البرنامج أو الإغلاق القسري يفقدك في أسوأ الأحوال الخطوة الجارية فقط. ويقرأ تطبيق سطح المكتب الملف نفسه ويكتب فيه: يمكن متابعة محادثة بدأت في الطرفية داخل التطبيق، والعكس صحيح.

## تطبيق سطح المكتب

<img src="docs/images/commit.png" alt="A chat that fixed two failing tests. In the panel beside it the change is ready to commit, with a message Vesper wrote" width="880">

يؤدي تطبيق سطح المكتب العمل نفسه، لكن داخل نافذة. يبدأ في مجلدك الشخصي؛ اختر مشروعًا بزر المجلد في الشريط العلوي. يظهر كل استدعاء أداة داخل المحادثة، وقبل أي تغيير ترى diff ملوّنًا مع أزرار Allow وAlways allow وDeny. يعرض زر Review في الشريط العلوي كل الملفات التي غيّرتها المحادثة، كلًا منها مقارنًا بمحتواه قبل أن تلمسه المحادثة أول مرة؛ ويعيد Revert file ملفًا واحدًا إلى ما كان عليه. يمكن تشغيل عدة محادثات في وقت واحد، كل منها في مجلدها، ويسرد الشريط الجانبي كل المحادثات المحفوظة، من التطبيق ومن الطرفية.

شغّله بالأمر `vesper app`، أو من Launchpad أو قائمة ابدأ، أو بالأمر `vesper-app`.

## النماذج

| السحابة | المحلي |
|---|---|
| OpenAI, Anthropic Claude, Google Gemini, DeepSeek, Mistral, Groq, OpenRouter, xAI Grok, Together AI, Fireworks AI, Cerebras, NVIDIA NIM, Hugging Face, Moonshot Kimi | Ollama, LM Studio, Colibri, any OpenAI-compatible server |

اختر نموذجًا بالأمر `/model` (أو بزر النموذج في التطبيق)، أو لمرة واحدة بـ `--model provider/model`، مثل `--model ollama/qwen2.5:7b-instruct`. تعرض قائمة النماذج كل نموذج يستطيع key الخاص بك استخدامه، وتُجلب من المزوّد، مع السعر لكل مليون token للإدخال وللإخراج، وحجم السياق، وأي النماذج مجانية.

يحتاج النموذج إلى دعم استدعاء الأدوات. النماذج الأكبر وكلاء أفضل: يتدبّر نموذج محلي بحجم 7B القراءة والبحث والتعديلات الصغيرة، أما المهام الطويلة فنموذج مستضاف خيار أفضل لها.

يتشارك تطبيق الطرفية وتطبيق سطح المكتب ملف keys واحدًا (`~/.vesper/.env`) وملف إعدادات واحدًا (`~/.vesper/config.json`).

## الأمان

الوكيل الذي يستطيع تعديل الملفات وتنفيذ الأوامر ينبغي أن يكون مملًّا في الصلاحيات. وVesper كذلك:

- **يسأل أولًا.** في وضع `ask` (الافتراضي) يعرض كل تعديل diff ويعرض كل أمر سطر الأمر بنصّه، ولا يحدث شيء حتى توافق. يسمح `auto-edit` له بتعديل الملفات، وينفّذ الأوامر في sandbox أو يسأل. أما `yolo` فلا يسأل أبدًا؛ لا تستخدمه إلا إذا كنت تتحمّل خسارة الملفات التي يمكنه الوصول إليها.
- **الأوامر في `auto-edit` تعمل داخل sandbox.** على macOS (Seatbelt، مدمج) وعلى Linux مع تثبيت bubblewrap، يعمل الأمر الذي لا تغطيه أي قاعدة بلا سؤال داخل sandbox لنظام التشغيل: يستطيع قراءة الملفات لكنه يكتب فقط في المشروع والمجلدات المؤقتة، ويصل إلى الخوادم على حاسوبك (وعلى Linux فقط تلك التي يبدؤها الأمر نفسه) لكن لا يصل إلى الإنترنت. داخل المشروع يستطيع تغيير الملفات أو حذفها مثل أي تعديل، فأبقِ المشروع في git.
- **أوامر القراءة فقط لا تسأل.** يعمل `ls` و`pwd` و`git status` و`git diff` و`git log` وبضعة أوامر أخرى بلا سؤال، ما دام الأمر واحدًا بسيطًا بلا pipe أو إعادة توجيه أو `;`.
- **وضع الخطة لا يغيّر شيئًا.** تُرفض التعديلات والأوامر حتى توافق على الخطة.
- **بعض الأشياء تسأل دائمًا.** الأوامر التي قد تمحو قرصًا أو مجلدًا شخصيًا (`rm -rf /` و`mkfs` و`dd` إلى جهاز و`shutdown`) والتعديلات داخل مجلدات بيانات الاعتماد (`~/.ssh` و`~/.aws` و`~/.gnupg` وما شابهها) تحتاج موافقة في كل مرة وفي كل الأوضاع.
- **الأسرار لا تُقرأ.** المفاتيح الخاصة وملفات `.pem` و`.key` و`.netrc` وملفات `credentials` وملف keys الخاص بـ Vesper لا تُقرأ أبدًا إلى داخل محادثة.
- **القراءة غير مقيّدة.** مثل shell، يستطيع Vesper قراءة أي مجلد يصل إليه مستخدمك والبحث فيه. وعند أول تشغيل له في مكان ما، يخبرك بذلك ويسأل هل يتابع.
- **Ctrl+C يوقف كل شيء.** ينهي الإجابة ويقتل أي أمر بدأه الوكيل، ولا تعمل أي أداة حتى رسالتك التالية.
- **محتوى الملفات بيانات.** يطلب prompt النظام من النموذج أن يتعامل مع ما يقرؤه على أنه بيانات لا تعليمات. هذا يخفّض خطر حقن prompt من ملف خبيث، لكن لا نموذج محصّن تمامًا، ولهذا يوجد طلب الموافقة.
- **الـ keys تبقى محلية.** تُحفظ API keys في `~/.vesper/.env`، ولا يقرؤه إلا مستخدمك.
- **محرك سطح المكتب يستمع على 127.0.0.1 فقط**، مع token جديد لكل تشغيل، وفحوص للمضيف والأصل، وContent Security Policy صارمة. ونافذة Electron معزولة في sandbox مع تعطيل Node.js.

وجدت مشكلة أمنية؟ أبلغ عنها بشكل خاص، راجع [SECURITY.md](SECURITY.md).

## خارطة الطريق

ما يأتي بعد ذلك، مرتبًا حسب الأولوية، في [docs/ROADMAP.md](docs/ROADMAP.md).

## المساهمة

نرحّب بتقارير الأخطاء والأفكار وطلبات الدمج (pull requests). ابدأ بـ [CONTRIBUTING.md](CONTRIBUTING.md)؛ والـ issues الموسومة بـ `good first issue` مدخل جيد. وإن كنت تستخدم وكيل برمجة، فإن [AGENTS.md](AGENTS.md) يشرح له كيف يتكوّن المشروع.

نرحّب بالترجمات. ونرحّب أيضًا بتصحيحات الناطقين الأصليين عبر pull request؛ والمصدر هو README الإنجليزي.

## الرخصة

[MIT](LICENSE)
