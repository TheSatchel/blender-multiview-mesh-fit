# 让大语言模型指导一次网格拟合

适用于能读取本地文件、写 JSON 并调用 Blender CLI 的对话代理。模型可以参与两处判断：从获准使用的拟合图上辨认可见的对应点，以及从初模的有向残差决定本轮该怎样动。Blender 负责测量和执行，决策随候选一起冻结。已经有人标好点时，模型只需要读取数值简报。仓库没有模型密钥依赖；模型推理发生在操作者选用的对话环境中。

## 给代理的任务

复制下面一段，把尖括号内容替换成自己的路径。留出标注交给最后一步使用。

> 请用 <场景.blend> 的 <目标网格> 做一次多视图拟合。拟合输入为 <正侧标注.json 或获准读取的拟合图及对应相机名>。已有标注时直接使用。若要读图，请使用原图像素坐标，把明确可见的地标映射到 Mesh 顶点组，对遮挡和深度不确定的部分记为未知。仅在已获授权的环境查看参考图。先固定相机和拒收阈值。运行 guided_fit.py inspect，读出每个拟合视图里残差最大的点、偏差方向和应保持的位置。用 observations、decision、unknowns、settings 四个字段写一份决策 JSON，说明本次参数的依据。用 apply 执行一次更新并冻结候选，之后才用 evaluate 读取 <留出标注.json>。报告拟合改善、留出退化以及无法判断的部分。

只有读图或标注的一步需要图像输入。若只有文本模型，提供拟合点坐标和轮廓即可。两个点是否对应、轮廓是否被遮挡存在歧义时，应从观测中省略；前后深度不能只据正面像素推断。需要新标注时，格式见 [README 的模型接入示例](../README.md#接入你自己的模型)。

## 复现一次有决策记录的运行

先按 README 的第一个命令生成瓶形示例，然后在仓库根目录执行。每个运行目录使用新名字。

```sh
# 输出初模的可见性、误差向量、双向轮廓误差和尺度
blender -b --factory-startup --disable-autoexec runs/vessel/scene.blend --python-exit-code 1 \
  -P scripts/guided_fit.py -- inspect runs/vessel/fit.json runs/brief.json

# 使用已经记录的模型决策。交互运行时替换成代理针对本次简报写出的 JSON
blender -b --factory-startup --disable-autoexec runs/vessel/scene.blend --python-exit-code 1 \
  -P scripts/guided_fit.py -- apply runs/vessel/fit.json examples/vessel/agent-decision.json runs/guided

# 重新打开冻结文件，读取验收标注
blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P scripts/mesh_fit.py -- evaluate runs/guided runs/vessel/holdout.json
```

模型决策能覆盖的求解参数包括影响半径、单步位移上限、增益和正则化强度。此入口沿用原标注、相机绑定和拒收阈值。决策原文和源文件 SHA-256 存入候选的 `fit-case.json`，由 `freeze.json` 校验。执行已有决策的命令是确定性重放；新任务中产生新决策需要实际运行一个对话模型。

## 实际决策及代价

此次仓库维护对话中的 Codex 读取了[瓶形初模简报](../examples/vessel/fit-brief.json)。正视瓶肩的目标方向是向右 13.60、向上 5.54 px，横向机位下则向左 5.42、向上 5.63 px。两视图的瓶底误差都小于 0.01 px。因此这轮保留瓶底约束，把影响半径由包围盒对角线的 20% 收窄至 12%，单步上限由 2.5% 降至 2%。[传给 Blender 的决策原文](../examples/vessel/agent-decision.json)

下表是同一初模、标注和相机下的实测，单位为像素。瓶形参照由程序生成，这次演示没有让模型从图像自动检测标志点。

| 留出斜侧指标 | 初模 | 默认求解 | 按模型决策求解 |
| --- | ---: | ---: | ---: |
| 三个定位点平均误差 | 3.52 | **0.93** | 1.28 |
| 两段轮廓平均双向距离 | 2.74 | 2.62 | **1.61** |

两份候选都通过既定的 2 px 单项退化门槛。模型引导的候选改善了斜侧轮廓，默认候选的定位点更准。这个公开示例此前已经跑过，适合检查“模型决策是否实际进入网格”，不能用来估算模型在全新留出数据上的增益。
