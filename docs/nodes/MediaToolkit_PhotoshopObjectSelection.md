# Photoshop 对象选择

`MediaToolkit_PhotoshopObjectSelection` · MediaToolkit/分割

使用 Photoshop 对象选择工具，根据单张完整 RGB 原图和单个原图像素坐标框 [x1,y1,x2,y2] 生成原图尺寸的 MASK，白色表示选中区域。右下端点 x2、y2 不包含在框内。仅支持单图单框。需要安装 ps-select 的 Windows 专机，执行时会占用前台鼠标，并在完成选区导出后请求关闭临时文档。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 单张完整 RGB 原图 [1,H,W,3]，浮点 0～1；不做裁切或缩放，整图写入临时 PNG 交给 Photoshop。 |
| crop_box | BOX | — | 单个原图像素坐标框 [x1,y1,x2,y2]，四个整数（Python 或 NumPy 整数，非布尔）；左上角为框起点，右下端点为半开区间端点，要求 0 ≤ x1 < x2 ≤ 宽、0 ≤ y1 < y2 ≤ 高。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | mask | MASK | 原图尺寸 MASK [1,H,W]，CPU float32 连续值 0～1；白色（1）表示选中区域，可能超出选框范围。 |
