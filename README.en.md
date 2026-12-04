# CloudShow

[中文](README.md)

Local point-cloud browser and scene metrics. It reads `Data/{module}/{scene}/*.xyz`, shows each frame in the browser, and evaluates a selected region. Metrics use only the XYZ values. Coordinates are in meters.

There are five entries:

- Ranging accuracy (测距准度)
- Fluctuation (波动)
- Plane-fit angle: yaw and pitch (平面拟合角度)
- Horizontal / vertical bend (水平/垂直弯曲度)
- Target composite (靶面综合): one selection runs the four items above

## Requirements

Python 3 is required. Dependencies are listed in [requirements.txt](requirements.txt):

- Flask
- NumPy
- PyYAML
- openpyxl

Install them from the repository root:

```bash
py -3 -m pip install -r requirements.txt
```

## Save a point cloud from the capture software

After the device is connected in ADAPS SPADIS Demo, click **Save** to store the current point cloud.

![Click Save in ADAPS SPADIS Demo](screenshot/软件保存点云.png)

## Where the files are saved

Saved records are under `SavedImages/Record_日期_时间/` in the capture software directory.

![Record folders under SavedImages](screenshot/点云文件位置.png)

## Place the files in CloudShow

Copy `PointCloud_*.xyz` from that record folder into `Data` in this repository. The first-level folder is the module, and the second-level folder is the scene:

```text
Data/
  Module1/
    Sample1/
      PointCloud_1191022785.xyz
    Sample2/
  Module2/
    Sample1/
```

CloudShow reads xyz files only. Frames in one scene are ordered by the numeric timestamp in the file name, and the sidebar slider follows that order.

## Start locally

From the repository root:

```bash
py -3 app.py
```

The app opens http://127.0.0.1:8765 in the browser. The address and port are `host` and `port` in [config.yaml](config.yaml). Add `--no-browser` to skip opening the browser.

## The window

After startup the page has two parts. The left side selects the module, scene, and frame. **完整点云范围** switches to the full point-cloud range, and **量化评估** opens quantitative evaluation. The status line at the bottom shows the current module, scene, frame index, and point count. The right side shows the current frame as a 3D point cloud, colored by Z from purple to yellow. Drag to rotate the view.

![CloudShow main window](screenshot/界面.png)

## Switch modules

The **模组** dropdown on the left lists the first-level folders under `Data`.

![Switch modules](screenshot/模组切换.png)

## Switch scenes

The **场景** dropdown lists the second-level folders of the current module. The frame slider below steps through every frame in that scene. The status line shows the frame index, timestamp, and point count.

![Switch scenes](screenshot/场景切换.png)

## Select a region

Open **量化评估** and enter one metric. Hold Shift and drag the left mouse button on the point cloud inside the dialog. The points inside the drag become an XYZ bounding box, which is applied to every frame in the scene. Choose **纳入** to include the box or **反选剔除** to exclude it. **清除框选** removes the existing boxes.

![Box-select on the dialog point cloud](screenshot/选框范围.png)

## Target composite

Choose **靶面综合** from the type list. After selecting a region, enter the ground-truth distance and the optional accuracy limit, fluctuation X, Yaw/Pitch limit, and bend limit, then click **计算**. The 角度门限 field in the screenshot is the Yaw/Pitch limit. It compares the absolute mean yaw and the absolute mean pitch with that limit.

![Target composite form](screenshot/靶面综合评估.png)

## Target composite result

The same selection is reported in four sections: ranging accuracy (measured distance and accuracy), fluctuation, plane-fit yaw and pitch with their pass/fail results, and horizontal/vertical bend. **保存结果** writes an xlsx file into the current scene folder.

![Target composite result](screenshot/靶面评估结果.png)
