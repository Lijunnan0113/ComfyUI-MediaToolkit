# 边界框生成掩码

`MediaToolkit_CreateMaskFromBBoxes` · MediaToolkit/掩码

按检测框生成与整批图像对应的矩形 MASK，1=框内。支持单框字典、框列表及逐帧框列表；单组框广播到整批，多组不足补空、超出截断。坐标四舍五入并裁剪到画布，输出 CPU float32。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 图像批量 [B,H,W,C]，仅用批量和尺寸。 |
| bboxes | BBOX | — | BBOX 检测框：字典、框列表或逐帧框列表，字段 x/y/width/height，label 可选；坐标为像素。 |
| class_name | STRING |  | 类别 label 精确筛选，去除首尾空格；空字符串=保留全部。 |
| fill_holes | BOOLEAN | True | True=按外部轮廓填充内部空洞；False=保留矩形并集原形状。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | mask | MASK | 与图像整批对应的二值 MASK，CPU float32 [B,H,W]，框内为 1。 |
