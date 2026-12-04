# CloudShow

[English](README.en.md)

本地点云浏览与场景量化。读取 `Data/{模组}/{场景}/*.xyz`，在浏览器里按帧查看点云，并对选区做量化评估。计算只用点的 XYZ，坐标单位为米。

量化入口有五项：

- 测距准度
- 波动
- 平面拟合角度（yaw、pitch）
- 水平/垂直弯曲度
- 靶面综合：同一次选区同时输出上面四项

## Requirements

需要 Python 3。依赖写在 [requirements.txt](requirements.txt)：

- Flask
- NumPy
- PyYAML
- openpyxl

在仓库根目录安装：

```bash
py -3 -m pip install -r requirements.txt
```

## 从采集软件保存点云

在 ADAPS SPADIS Demo 中连接设备后，点击 **Save** 保存当前点云。

![在 ADAPS SPADIS Demo 中点击 Save](screenshot/软件保存点云.png)

## 点云文件位置

保存结果在采集软件目录下的 `SavedImages/Record_日期_时间/`。

![SavedImages 下的 Record 文件夹](screenshot/点云文件位置.png)

## 放到 CloudShow

把该记录目录中的 `PointCloud_*.xyz` 拷到本仓库的 `Data` 下。一级文件夹是模组，二级文件夹是场景：

```text
Data/
  Module1/
    Sample1/
      PointCloud_1191022785.xyz
    Sample2/
  Module2/
    Sample1/
```

CloudShow 只读取 xyz。同一场景内的帧按文件名中的数字时间戳排序，侧栏滑块按这个顺序切换。

## 本地启动

在仓库根目录启动：

```bash
py -3 app.py
```

默认在浏览器打开 http://127.0.0.1:8765 。地址和端口写在 [config.yaml](config.yaml) 的 `host`、`port`。不需要自动打开浏览器时，加上 `--no-browser`。

## 界面

启动后页面分成左右两块。左侧选择模组、场景和帧，可勾选 **完整点云范围**，并打开 **量化评估**。底部状态显示当前模组、场景、帧序号和点数。右侧是当前帧的三维点云，颜色按 Z 从紫到黄，可以旋转查看。

![CloudShow 主界面](screenshot/界面.png)

## 模组切换

左侧 **模组** 下拉框对应 `Data` 下的一级文件夹。

![切换模组](screenshot/模组切换.png)

## 场景切换

**场景** 下拉框对应当前模组下的二级文件夹。下方帧滑块切换该场景里的每一帧，状态栏显示帧序号、时间戳和点数。

![切换场景](screenshot/场景切换.png)

## 框选范围

点击 **量化评估** 并进入某一项后，在弹窗内的点云上按住 Shift 拖拽左键。命中的点变成一个 XYZ 包围盒，并套用到该场景的每一帧。可选 **纳入** 或 **反选剔除**，**清除框选** 会去掉已有包围盒。

![在弹窗点云上框选](screenshot/选框范围.png)

## 靶面综合评估

在类型列表中选择 **靶面综合**。框选后填写实际距离，以及可选的准度门限、波动 X、Yaw/Pitch 门限和弯曲度门限，再点 **计算**。截图里的角度门限就是 Yaw/Pitch 门限，分别比较 yaw、pitch 平均值的绝对值。

![靶面综合表单](screenshot/靶面综合评估.png)

## 靶面评估结果

同一次选区按四段给出结果：测距准度（测得距离与准度）、波动、平面拟合角度（yaw、pitch 及判定）、水平/垂直弯曲度。点击 **保存结果** 后，xlsx 写在当前场景目录下。

![靶面综合计算结果](screenshot/靶面评估结果.png)
