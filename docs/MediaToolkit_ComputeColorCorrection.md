# 计算色卡校正矩阵

`MediaToolkit_ComputeColorCorrection` · MediaToolkit/色彩

以首帧色卡的网格采样拟合 Finlayson 2015 根多项式矩阵。沿用内部 uint8 量化、sRGB 编码空间及 colour-science 优先/NumPy SVD 后备路径；矩阵记录实际求解来源。输出依次为版本矩阵、采样 RGB、误差和调试图，不处理整批。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| source_image | IMAGE | — | 色卡 IMAGE；仅取首帧，RGBA 丢弃 alpha，内部按 uint8 RGB 计算。 |
| poly_order | INT | 2 | 1 至 4 阶：分别使用 3、6、13、22 个有序根多项式基函数；阶数越高需要更多有效色块。 |
| chart_rows | INT | 4 | 网格行数，1 至 10；默认 ColorChecker 为 4 行。 |
| chart_cols | INT | 6 | 网格列数，1 至 10；默认 ColorChecker 为 6 列。 |
| sample_radius | INT | 10 | 色块中心方形采样半径，单位像素，1 至 50；越界部分截到图像边缘。 |
| use_preset | BOOLEAN | True | 开启：自定义目标值为空时用包内 CC24 标准；关闭：为空时输出空矩阵和状态，不改用其他标准。 |
| detect_chart | BOOLEAN | True | 开启：尝试四边形检测及透视校正，失败回退全图网格；关闭：直接按全图网格采样。 |
| target_values | STRING |  | 每行至少三个RGB数值，可用空格、逗号或制表符。保留旧解释：全部目标值的最大值大于10才除255，否则直接视为规范化值；[1,1,1]代表白色。最大值在1至10之间时目标会超出通常0至1范围，请使用规范化0至1或最大值大于10的0至255标准。非空时优先于预设。 |
| reverse_rows | STRING |  | 逗号分隔零起始行号，如1,3；这些完整采样行从右向左与目标值对齐，空串保持从左向右。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | correction_matrix | STRING | 带协议版本、sRGB编码空间、实际求解路径和有序基函数的 JSON STRING；只交给对应应用节点。 |
| 1 | sample_rgb | STRING | 按色块顺序输出真实uint8 RGB均值的JSON，范围0至255；已按倒序行选项调整。 |
| 2 | fit_error | STRING | 每块及每通道的拟合绝对误差 JSON；百分数表示 0至1 量程比例；不足色块时为状态文字。 |
| 3 | debug_grid | IMAGE | 首帧 CPU float32 RGB 图；网格采样点及检测边界可视化，范围0至1。 |
