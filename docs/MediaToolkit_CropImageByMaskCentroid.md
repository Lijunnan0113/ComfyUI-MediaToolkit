# 遮罩质心裁剪

`MediaToolkit_CropImageByMaskCentroid` · MediaToolkit/图像

用首张 MASK 中大于 0.5 的区域质心定位，共用裁剪框处理整批图像和整批 MASK。裁剪尺寸由宽高比与 scale 决定；空 MASK 使用图像中心。无旋转时保留 tensor dtype/设备，旋转时转 CPU 8 位后输出 float32，黑色补边。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 整批图像 [B,H,W,C]，共用由首张 MASK 决定的裁剪框。 |
| mask | MASK | — | 批量掩码 [B,H,W]；首张大于 0.5 的区域用于质心，所有掩码应用相同裁剪。 |
| aspect_ratio | COMBO | 1:1 | 1:1=正方形；4:3、3:4、16:9、9:16、3:2、2:3、21:9、9:21、5:4、4:5=对应宽高比；custom=自定义宽高比。 |
| custom_w | INT | 1 | custom 模式宽度比例整数，1～100。 |
| custom_h | INT | 1 | custom 模式高度比例整数，1～100。 |
| scale | FLOAT | 1.0 | 符合目标比例的最大裁剪框的线性倍率，范围 0.05～1；1 仍可能因宽高比裁掉原图。 |
| rotation | FLOAT | 0 | 裁剪后旋转角度，度，正=顺时针、负=逆时针，范围 -180～180；保持裁剪尺寸并补黑边。 |
| offset_x | INT | 0 | 裁剪中心水平偏移，占原图宽度百分比，正=右、负=左，范围 -100～100。 |
| offset_y | INT | 0 | 裁剪中心垂直偏移，占原图高度百分比，正=下、负=上，范围 -100～100。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | cropped_image | IMAGE | 整批裁剪图像；无旋转保留输入 dtype/设备，旋转时 CPU float32 8 位量化。 |
| 1 | cropped_mask | MASK | 整批裁剪掩码；无旋转保留输入 dtype/设备，旋转时 CPU float32 8 位量化。 |
