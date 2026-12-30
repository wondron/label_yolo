# label_yolo

通用的 YOLO 目标检测标注工具。装在服务器上，几台电脑用浏览器打开就能一起标；图片、标注、模型都存在服务器上。也可以只在自己的电脑上用。

- **多个项目**：每个项目有自己的图片、类别和模型，互不影响
- **导入**：从自己的电脑传图片、整个文件夹、视频（自动抽帧）；也能直接用服务器上已经有的数据，YOLO 标注会一起带进来
- **标注**：画框、改类别，改完自动存；键盘能完成绝大多数操作
- **模型先标**：上传 ONNX 模型，让它先标一遍，人来确认和改错。确认过的才算数
- **分类器**：从一个类别里再挑出一类，比如从人头里挑出后脑勺。用标好的框训练，自动标注时接着用，也能下载到别的程序里用
- **标注质检**：用模型把标好的图片再查一遍，找出漏标、多标、类别点错、框画歪的，逐处按模型改或者不改
- **导出**：标准的 YOLO 数据集（`data.yaml`、`images`、`labels`），下载 zip，或者直接在服务器上训练

没有数据库。标注就是标准的 YOLO txt，全部是普通文件，随时能用别的工具处理或者整个拷走。

## 在自己的电脑上用

要有 Python 3.11 以上和 Node.js 22（22.12 以上）或 24。

```bash
git clone https://github.com/wondron/label_yolo.git
cd label_yolo/frontend
npm ci
npm run build                                     # 页面，构建一次就行
cd ../backend
pip install -r requirements.txt onnxruntime       # 有 NVIDIA 显卡：把 onnxruntime 换成 "onnxruntime-gpu[cuda,cudnn]"
python main.py
```

打开 <http://127.0.0.1:8350>。这样启动只有这台电脑自己能打开，不用密码。

要在这里训练分类器（把一个类别的框分成两类，比如从人头里挑出后脑勺），还要另装两个包，装好重启后端。不训练就不用装，已经训练好的分类器照常能用：

```bash
pip install torch onnx                            # 没有 NVIDIA 显卡也能训练，几千个框要几分钟
```

## 部署到服务器

### 用 Docker

```bash
git clone https://github.com/wondron/label_yolo.git
cd label_yolo
cp .env.example .env      # 打开它，至少把密码 LABEL_YOLO_PASSWORD 填上
docker compose up -d --build
```

在别的电脑上打开 `http://服务器的IP:8350`，输入密码。打不开的话，先看服务器的防火墙有没有放行这个端口。

`.env` 里还能设：

| 设置 | 作用 |
| --- | --- |
| `PORT` | 端口，默认 8350 |
| `DATA_DIR` | 数据存在服务器的哪儿，默认是仓库里的 `data` |
| `DATASETS_DIR` | 服务器上已经有的数据放在哪儿。它在容器里是 `/datasets`，页面上「从服务器文件夹导入」能看到。只读，不会改它 |
| `COMPOSE_FILE` | 有 NVIDIA 显卡、装好了 NVIDIA Container Toolkit 时，照 `.env.example` 里写的打开，模型就用显卡跑 |
| `NODE_IMAGE` 等四项 | 国内服务器下载慢时，换成镜像站 |

容器里是用 root 跑的，所以 `DATA_DIR` 里的文件属于 root：别的用户能读（比如直接拿去训练），要改得用 `sudo`。

镜像里没有训练分类器要用的 PyTorch。要训练的话，容器起来以后装一次；升级或者改了 `.env` 以后容器是新建的，要再装一次：

```bash
docker compose exec label-yolo pip install torch onnx
docker compose restart
```

### 不用 Docker

1. 在服务器上照上面「在自己的电脑上用」构建页面、装依赖（建议装在 `backend/.venv` 里：`python3 -m venv .venv`）。服务器上没有 Node.js 的话，在自己电脑上构建，把 `frontend/dist` 整个拷过去。
2. 新建 `backend/config/config.local.yaml`。它不进 git，只写和 [config.yaml](backend/config/config.yaml) 不一样的：

   ```yaml
   SERVER_CONFIG:
     host: 0.0.0.0            # 让别的电脑能连上
     password: "你的密码"      # 至少 6 个字符，要加引号
   STORAGE_CONFIG:
     data_dir: /data/label_yolo
     allowed_roots:           # 服务器上的哪些文件夹能在页面上用。不写就只有 data_dir
       - /data/datasets
   ```

3. `python main.py` 启动。要开机自动启动，用 [deploy/label-yolo.service](deploy/label-yolo.service)，改好里面的用户和路径，用法写在文件开头。

只能跑一个进程，不要开多个 worker：后台任务和文件锁都在进程里。

### 从公网访问

密码是明文传的，所以不要把端口直接开到公网。用 VPN，或者在前面放一个带 HTTPS 的 nginx，写法见 [deploy/nginx.conf](deploy/nginx.conf)：

- 后端自己的端口不要再对外开：用 Docker 时在 `.env` 里写 `PORT=127.0.0.1:8350`；不用 Docker 时 `host` 写 `127.0.0.1`，密码照样要设。
- nginx 必须把 `Host` 原样传过来，否则登录会被拒绝。

### 备份、升级、换密码

- **备份**：`DATA_DIR`（或 `data_dir`）就是全部数据，用 `rsync` 之类的整个拷走就行。里面各个项目的 `.cache` 可以不备份。
- **升级**：`git pull`，然后 `docker compose up -d --build`；不用 Docker 的话，重新构建页面、重新装依赖、重启。
- **换密码**：改完重启。所有人都要重新登录。

## 怎么用

1. **新建项目**：填名字和类别，一行一个，顺序就是编号。已经有标签文件（一行一个类别的 txt）时可以直接读进来。已经有训练好的模型的话，类别顺序最好和它一样。
2. **导入图片**（「图片」页）：
   - **从自己的电脑**：把图片、文件夹或视频拖进来，或者点按钮选。选文件夹时里面的图片（包括子文件夹）一起传，算一批。断网了点「接着传」，已经传好的不会重传。
   - **从服务器**：点「浏览…」选一个文件夹。认得 `images/` 加 `labels/` 的 YOLO 目录，也认图片和 txt 放在一起的；类别名从 `classes.txt` 或 `data.yaml`（叫别的名字的 yaml 也行）里读，按名字和项目的对上；选的文件夹里没有写类别名的，按编号对，所以名字不一样时（数据集叫 `person`，项目叫 `human`），选到 `images/train` 这一层，再选 `images/val`，一次导一个。框伸到图片外面的部分会切掉。图片是复制进来的，原来的文件夹不动。
   - 内容一样的图片只留一份，所以同一个文件夹可以反复传，只会补上新的。
3. **标注**：在图上拖动画框，改完自动存。画布上的框只有颜色，鼠标停上去或者选中了，才显示是哪个类别。中途断网的话，页面会一直重试，连上了自动补存，别关掉页面就行。画布下面那条是全部图片的进度，点哪儿跳到哪儿。
   - 训练、自动标注、导出都是一批一批选的。只想用其中一部分图片时，先把它们单独分成一批：点图片列表上面的「选择」，勾好以后点「挪到另一批」，标注跟着一起过去。按住 `Shift` 点，中间的一起勾上。
4. **训练分类器**（可以跳过）：两个类别长得像、检测模型分不好的时候用。先两类都标一些，再到「分类器」页选从哪个类别里挑、挑出来算哪个类别，点「开始训练」。
   - 每个类别至少要 20 个够大的框，多一些才准。够大是指短边不小于「最小边」，默认 80 像素；更小的框不拿来训练，自动标注时也不判。
   - 拿哪几批图片训练可以勾。勾上的批次，要已经把里面够大的、该挑出来的框都改成了挑出来的那一类：还标着原来那一类的，训练时一律当成不该挑的。没改完的批次先别勾；只想用一部分图片，就在「标注」页把它们挪到单独的一批，只勾那一批。
   - 训练完会拿没参加训练的图片检验，列出每个阈值能找出多少、错挑多少。点一行就用那个阈值，不用重新训练。
   - 「自动标注时用它」勾着，模型标出来的这两类框就由它再分一遍，所以检测模型不会分这两类也没关系。
5. **让模型先标**（可以跳过）：在「自动标注」页选要标的批次，上传 ONNX 模型，对好类别。
   - 同名的类别自动对上；名字不一样的要自己选（比如模型里叫 `person`，项目里叫 `human`），没选的不会标。选好马上记住，标注页按 `A` 只标一张时用的也是它。
   - 模型标出来的是「待确认」：都对按 `S`，有错就改，确认之前不会导出。人标过的不会被它动。
6. **标注质检**（可以跳过）：有了训练好的模型，在「标注质检」页让它把标好的图片再查一遍。自动标注标的是没标过的，质检查的是标好的，各管各的。
   - 模型和标注对不上的列出来，差得多的在前：漏标、多标、类别不同、没对齐。检查的时候一个标注都不动。
   - 每一处由你定：按模型改，或者不改，都能撤销，撤销以后标注文件和原来一模一样。模型也会错，看一眼再点。
   - 点图放大看，用键盘最快：`A` 按模型改，`S` 不改，做完自动到下一张；`←` `→` 换图；`E` 去「标注」页自己改，改完点「回到标注质检」，还在原来那一张。
   - 类别对应和自动标注用同一份，开着的分类器也用上。模型标不出来的类别不比，页面上会写明有多少个框没比。
   - 结果存在项目里，重启也还在，只留最近一次的。
7. **导出**：选批次和训练、验证怎么分。视频建议用「每批取最后一段」：相邻的帧几乎一样，随机分的话验证的分数会虚高。建过分类器的话，默认把挑出来的类别并回原来的类别，检测模型就不用学怎么分它们；不想并就去掉勾，项目里的标注都不变。导出以后：

   ```bash
   yolo detect train model=yolo11n.pt data=解压出来的文件夹/data.yaml epochs=100 imgsz=640
   ```

   - `model=` 换成别的也一样，比如 `yolo26x.pt`。大的、小的可以配合着用：数据还不多、还没查干净的时候训练大的，导出成 ONNX 传回来，让它帮着标新图片、查标好的图片；数据弄好以后再训练小的，放到设备上。
   - 在服务器上训练就不用下载，页面上能直接复制 `data.yaml` 的路径（用 Docker 时那是容器里的路径，`/data` 对应 `DATA_DIR`）。
   - ultralytics 要用 8.4.167 或更新的版本。YOLO26 从 8.4 开始才有；更早的版本检查数据集时可能会改写图片文件，而在服务器上，导出来的图片和项目里的是同一份。
   - 开始训练时看一眼 `Scanning` 开头的那两行，`corrupt` 应该是 0。不是 0 的话，下面会写出是哪几张，它们不会拿来训练。
   - 类别名里有中文的话，第一次训练会先下载一个 22 MB 的字体，下完才开始。网慢就先下好，放到 `~/.config/Ultralytics/Arial.Unicode.ttf`；完全不能上网时它会跳过，只是它画出来的图上中文是方块。

模型要用 ultralytics 导出的 ONNX 检测模型：`yolo export model=best.pt format=onnx`。YOLOv8、YOLO11、YOLO26 从 n 到 x 都可以；`imgsz`、`nms`、`dynamic`、`quantize=16`（旧版本叫 `half`）怎么选都行。没有显卡也能用大模型，只是慢一些：`yolo26x` 标一张图，14 核的处理器大约 0.35 秒，RTX 4060 大约 0.04 秒。

### 常用的键

| 键 | 作用 |
| --- | --- |
| `W` `Q` | 下一张、上一张 |
| `1`–`9` | 选类别；选中了框时改它的类别 |
| `S` | 模型标的都对，确认，去下一张 |
| `N` | 图里没有目标（负样本），去下一张 |
| `X` | 跳过这张，不进数据集 |
| `C` | 把上一张的框复制过来 |
| `A` | 让模型标这一张 |
| `Delete` | 删除选中的框 |
| `Ctrl+Z` | 撤销 |

完整的在页面右上角「?」里。

### 几个人一起标

大家用同一个密码。分着标不同的批次就不会碰到一起；两个人正好改了同一张，后存的那个会收到提示，不会把先存的盖掉。

## 项目文件夹里有什么

```text
project.json                 项目的名字、说明
classes.txt                  每行一个类别，行号（从 0 开始）就是编号
images/<批次>/<图片>.jpg      图片。文件名最后 12 位是内容的指纹，用来认出重复的
labels/<批次>/<图片>.txt      标注，每行「类别 中心x 中心y 宽 高」，按图片宽高归一化
labels/<批次>/<图片>.skip     这张跳过
labels/<批次>/<图片>.auto     模型标的、还没确认的，比 txt 多一列置信度
batches/<批次>.json          这一批叫什么、从哪儿来
models/                      上传的 ONNX 模型
auto_label.json              自动标注选的模型、置信度和类别对应
label_check.jsonl            最近一次标注质检的结果，和每一处改没改
classifiers/<编号>-<编号>.json   分类器的设置和检验结果，两个编号是它分的两个类别
classifiers/<编号>-<编号>_<序号>.onnx   训练出来的分类器模型
exports/                     导出的数据集
.cache/                      缩略图和正在上传的文件，服务停着的时候可以删
```

- 没有 txt 是还没标；空的 txt 是看过了，图里没有目标（负样本）。
- 用脚本或别的工具改了 txt，页面上马上能看到。图片不要直接放进 `images/`，也不要自己在里面换批次，请在页面上导入、挪动。
- 标注里存的是类别编号，所以类别只能往后加、改名，或者删掉没用过的最后一个。
- 整个项目文件夹可以拷到别的机器上，用「打开已有项目」加进来。

## 在别的程序里用分类器

训练好的分类器可以下载成一个 zip，里面有两个文件：

- `model.onnx`：模型，OpenCV 能直接读
- `model.json`：两个类别叫什么，和下面用到的几个数

给一张图和图上的一个框，照下面六步算。差一步，算出来的就和这里不一样：

1. 框用像素，可以是小数：左上角 `(x1, y1)`、右下角 `(x2, y2)`。YOLO 标注里是比例，要乘图片的宽高。短边 `min(x2 - x1, y2 - y1)` 不到 `min_side` 的框不要判，这么小的没有训练过。
2. 以框的中心为中心取一个正方形，边长 `side = max(x2 - x1, y2 - y1) * crop_scale`。取整都是加 0.5 再往下取：`left = floor((x1 + x2) / 2 - side / 2 + 0.5)`，`top` 同理，边长 `edge = max(floor(side + 0.5), 1)`。
3. 正方形超出图片的部分，用图片边缘的像素补（`BORDER_REPLICATE`）。
4. 缩放到 `input_size` × `input_size`，还是 BGR 彩色：缩小用 `INTER_AREA`，放大用 `INTER_LINEAR`。
5. 送进模型。输入 `image` 是 1×3×64×64 的 float32，直接放 0～255 的 BGR：不要除 255，不要换成 RGB，不要减均值，这些模型里面都做了。
6. 输出 `probability` 是 1×2，两个类别各有多大的把握，加起来是 1。第 `picked_output` 个（从 0 数）大于 `threshold`，就算「挑出来的类别」`picked_class`，不然算原来的 `base_class`。

用 Python 写出来是这样，只要有 OpenCV：

```python
import json
import math
from pathlib import Path

import cv2

info = json.loads(Path("model.json").read_text("utf-8"))
net = cv2.dnn.readNetFromONNX("model.onnx")


def certainty(image, x1, y1, x2, y2):
    """有多大的把握，这个框是 picked_class。image 是 cv2.imread 读出来的，框用像素。"""
    side = max(x2 - x1, y2 - y1) * info["crop_scale"]
    left = math.floor((x1 + x2) / 2 - side / 2 + 0.5)
    top = math.floor((y1 + y2) / 2 - side / 2 + 0.5)
    edge = max(math.floor(side + 0.5), 1)
    height, width = image.shape[:2]
    inside = image[max(top, 0) : top + edge, max(left, 0) : left + edge]
    square = cv2.copyMakeBorder(
        inside, max(-top, 0), max(top + edge - height, 0), max(-left, 0), max(left + edge - width, 0),
        cv2.BORDER_REPLICATE,
    )
    size = info["input_size"]
    crop = cv2.resize(square, (size, size), interpolation=cv2.INTER_AREA if edge > size else cv2.INTER_LINEAR)
    net.setInput(cv2.dnn.blobFromImage(crop, 1.0, swapRB=False))
    return float(net.forward()[0, info["picked_output"]])


image = cv2.imread("photo.jpg")
box = (120, 40, 260, 215)  # 左上角和右下角
if min(box[2] - box[0], box[3] - box[1]) < info["min_side"]:
    print("框太小，不判")
else:
    sure = certainty(image, *box)
    print(info["picked_class"] if sure > info["threshold"] else info["base_class"], f"{sure:.4f}")
```

在板子上用：C++ 里 `cv::dnn::readNetFromONNX` 能直接读这个模型。要转成别的格式（比如 RKNN），输入按 0～255 的 BGR 填，均值填 0、标准差填 1，因为归一化已经在模型里了。

## 开发

```bash
cd backend && pip install -r requirements.txt -r requirements-dev.txt onnxruntime && python main.py
cd frontend && npm ci && npm run dev      # http://localhost:5185，/api 自动转发到 8350
```

测试：

```bash
cd backend && python -m unittest discover -s tests -t .
cd frontend && npm test                   # 画框、筛选、保存这些逻辑
npx playwright install chromium           # 第一次要装浏览器
npm run build && npm run test:e2e         # 用真的浏览器连真的后端走一遍
```

浏览器测试默认用 `python` 启动后端，要用别的就设环境变量 `E2E_PYTHON`。测试的数据在 `frontend/e2e/.tmp` 里，不进 git，下次开跑时自动清掉，不会越攒越多。真的训练分类器的测试（后端几个、浏览器一个）要装 PyTorch，没装会跳过。

后端是 FastAPI，接口文档在 `/docs`。`backend/app` 里：`api` 是接口，`services` 是导入、自动标注、训练分类器、标注质检、导出这些过程，`repositories` 管文件怎么存，`clients` 是解码图片视频、跑模型和训练分类器用的模型（只有它用 PyTorch，训练时才加载），`workers` 是后台任务。前端是 React + TypeScript，`frontend/src/features` 里一个页面一个文件夹，接口、数据的样子和不画界面的逻辑在 `frontend/src/entities`，各页共用的弹窗、提示、按钮说明在 `frontend/src/shared`，样式在 `frontend/src/styles`。
