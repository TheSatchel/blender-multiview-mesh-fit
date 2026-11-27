# Blender Multiview Mesh Fit

An LLM-guided Blender workflow for fitting a mesh to annotated orthographic views and testing it from a held-out camera.

输入一个 Blender 网格、固定相机和参考图上量得的二维点或轮廓。工具把像素偏差换成一次平滑的三维顶点位移，保存更新前后的两个可编辑模型，再从独立视图测量改善和退化。

**定位点按语义命名。** 例如，两个角色都可以用 `nose.tip` 表示鼻尖，一个瓶子则可以使用 `rim.near` 表示瓶口近侧。每个模型通过配置把点名映射到自己的顶点。更换模型、拓扑、相机名和图片分辨率时，求解代码可以保持原样。[人头定位点模板](profiles/head.json) · [瓶形示例](examples/vessel/make_demo.py) · [跨拓扑测试](tests/check_portability.py)

## 大语言模型怎样参与拟合

有本地文件与 Blender 执行权限的模型可以读取获准使用的拟合图，确定哪些地标可以跨视图对应；也可以直接使用现有数字标注。工具随后把初模在各视图的**有向像素残差**交给模型。模型写下该动哪里、哪里应保持、影响半径和单步上限。Blender 读取这份 JSON 完成顶点更新，将决策与候选一起冻结，再用留出视图检验。

瓶形示例里，模型根据两视图中“瓶肩明显偏移、瓶底已对齐”的测量，决定缩小形变影响范围。留出轮廓平均误差从默认求解的 2.62 降至 1.61 px，定位点平均误差则从 0.93 增至 1.28 px。下面的示例命令可直接重放默认求解；要让代理作出新决策或重放已记录的决策，请使用引导流程。

[给模型的任务提示与可执行步骤](docs/agent-workflow.md) · [模型读取的简报](examples/vessel/fit-brief.json) · [实际用于修形的模型决策](examples/vessel/agent-decision.json)

## 跑通一个完整示例

需要 Blender 及其自带的 Python 和 NumPy。以下命令在仓库根目录执行，已在 macOS / Blender 5.3.0 验证。如果 Mac 上没有配置 `blender` 命令，可用 `/Applications/Blender.app/Contents/MacOS/Blender` 替换。示例完全由几何生成，可离线运行。

```sh
# 1. 生成演示网格、三台相机、拟合标注与独立验收标注
blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P examples/vessel/make_demo.py -- runs/vessel

# 2. 只读拟合标注，执行一次更新并冻结文件
blender -b --factory-startup --disable-autoexec runs/vessel/scene.blend --python-exit-code 1 \
  -P scripts/mesh_fit.py -- fit runs/vessel/fit.json runs/first

# 3. 重新打开冻结的两个文件，读取留出标注并复测
blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P scripts/mesh_fit.py -- evaluate runs/first runs/vessel/holdout.json
```

打开 `runs/first/initial.blend` 和 `candidate.blend` 比较网格。拟合命令要求输出目录为空或尚未创建。示例的预期验收结果为 `Holdout: passed | paired: 5 | regressions: []`。

| 瓶形示例实测 · 原图像素 | 初模 | 更新后 |
| --- | ---: | ---: |
| 第一拟合视图，3 个定位点平均误差 | 6.59 | 1.70 |
| 第二拟合视图，3 个定位点平均误差 | 3.83 | 1.01 |
| 独立斜侧视图，3 个定位点平均误差 | 3.52 | 0.93 |
| 独立斜侧视图，2 段外轮廓平均双向距离 | 2.74 | 2.62 |

这是已知形变的合成示例。最后一行改善较小，也说明单看定位点不能判断整段轮廓是否贴合。

## 接入你自己的模型

1. 在场景里选一个静态、独占网格数据的 Mesh 对象，并准备若干正交相机。相机名称、方向、位移、正交尺度、画幅和像素宽高比来自场景。相机和模型应当在同一帧与参考图对齐。
2. 为每个跨视图可辨认的位置取一个稳定的 ID。推荐在编辑模式下选中一个顶点，把它加入单顶点组。组名可以跟 ID 相同，也可以在配置中映射到已有名称。
3. 在原图读取目标像素。原点为左上角像素中心 `[0, 0]`，u 向右，v 向下。标注画幅须等于场景最终渲染分辨率。每个视图只填写可辨认的点，遮挡或未知的对应可以省略。
4. 把拟合观测和留出观测放进不同 JSON 文件。在读取留出标注前确定相机和验收阈值，然后分别运行上面的 `fit` 和 `evaluate`。

### 通用点位和模型绑定

以下是适用于人头的可选词表。瓶身、机械件和其他对象可以自行定义词表。点名中的左右按**对象自身**的左右，切换视角时沿用同一个 ID。

| 稳定 ID | 对不同模型采用同一取点定义 |
| --- | --- |
| `nose.tip`、`chin.bottom` | 鼻尖表面点、正中颏底点 |
| `eye.inner.L/R`、`eye.outer.L/R` | 内眼角、外眼角 |
| `lid.upper.mid.L/R`、`lid.lower.mid.L/R` | 两眼角之间，沿睑缘取中点；同一数据集固定取点规则 |
| `ear.lobe.L/R`、`lip.corner.L/R` | 耳垂下端、两唇相交的嘴角 |
| `lip.seam.center` | 唇缝中点 |

表中 `L/R` 表示两个独立条目，例如 `eye.outer.L` 和 `eye.outer.R`。模板默认绑定同名顶点组。下面的示例假定配置位于仓库根目录，使用模板，同时对两个点采用这个网格自己的绑定：

```json
{
  "mesh": "HeadMesh",
  "binding_profile": "profiles/head.json",
  "bindings": {
    "nose.tip": {"group": "NoseTipMarker"},
    "eye.outer.L": {"vertex": 183}
  },
  "holdout_max_regression_px": 2.0,
  "views": {
    "view_01": {
      "camera": "Ortho_A",
      "landmarks": {"nose.tip": [251, 178], "eye.outer.L": [291, 140]},
      "contours": {
        "cheek.visible": {"edge": "right", "points": [[303, 175], [300, 183], [296, 191]]}
      }
    }
  }
}
```

这些像素和索引只演示格式。组名支持跨网格复用；`vertex` 是当前网格的零基顶点编号，重拓扑后须重新绑定。一个组只能包含一个正权重顶点。可完全省略 `binding_profile`，只提供自己的 `bindings`；模板路径相对于拟合 JSON。局部绑定优先，只有在观测中出现的点才需要实际绑定。纯外轮廓任务可省略所有点绑定。

留出文件仅提供另一台固定相机及其观测，共享冻结时保存的点位绑定。它使用与拟合相同的 `landmarks` 和 `contours` 格式：

```json
{
  "views": {
    "inspection": {
      "camera": "Ortho_Held",
      "landmarks": {"nose.tip": [212, 181]}
    }
  }
}
```

### 几何更新与验收

- **定位点。** 求解器将每台正交相机表示为从世界坐标到像素的仿射投影，用投影的两个方向分量把二维残差传回三维。模型旋转、平移或具有非均匀缩放时，仍在世界空间计算，再写回局部顶点坐标。相机方向缺少支持的深度不能由单视图确定。
- **轮廓。** `left/right` 在逐行扫描中取最左/最右外缘，`top/bottom` 在逐列扫描中取最上/最下外缘。模型→目标、目标→模型两个方向都计算到线段的距离，并插值回实际网格边。对眼睑、刻线和孔洞等内部特征，应使用定位点。局部轮廓须落在初模能覆盖的扫描线区间。
- **平滑位移。** 用高斯径向基和正则化最小二乘同时满足各视图约束。可选 `settings` 的默认值为 `gain=0.75`、`radius_fraction=0.2`、`max_step_fraction=0.025`、`ridge=0.002`。半径和位移上限都按目标网格世界包围盒对角线的比例定义。
- **验收。** `fit-results.json` 保存每个点的预测、目标、有向残差和可见性，以及每段轮廓的两个方向距离。`freeze.json` 记录两个模型、解析后的配置及求解脚本的散列。`evaluate` 核对散列并拒绝与拟合相机相同的投影。任一共同可见点或轮廓的误差增量超过预设阈值，即记为 `rejected`；没有可配对观测，或原来可见的点失去可见性且无其他拒收项，记为 `inconclusive`。结果写入 `holdout-results.json`。`passed` 表示各项退化未超门槛，绝对误差仍需结合任务判断。

适用范围是单个静态网格的正交、全画幅观测。点位可见性检查考虑目标网格自身遮挡、取景范围和相机裁剪。外轮廓按整个目标网格求取；请使用完整在取景与裁剪范围内的目标，排除被其他对象挡住的边界。使用修改器或形态键的模型，可先烘焙副本再拟合。当前的二维目标来自事先标注的坐标。

## 验证跨拓扑绑定

```sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P tests/check_portability.py
```

测试在一个经过旋转、平移和非均匀缩放的四面体上注入 4 px 偏移。第一次用共享配置中的命名顶点组，第二次重排顶点并覆盖为新编号。两次使用同一个语义 ID，实测剩余误差均为 **1.006 px**。测试还验证有意退化的留出点会被拒收，复用拟合投影也会被识别。

## 方法参考

轮廓残差回传到几何的思路参考了 [image-to-sculpt 的 fit.py](https://github.com/gokayfem/image-to-sculpt/blob/main/skills/image-to-sculpt/scripts/i2s/fit.py)。固定机位和保存可比较候选的做法参考了 [mesh-jig](https://github.com/Joe975/mesh-jig)。本项目的求解、合成示例与测试均在本地 Blender/Python 中运行。
