## MODIFIED Requirements

### Requirement: IMG-08 Protocol-specific controls

节点 SHALL 由同一组协议能力定义驱动 Schema、画布选项、服务端校验与请求映射。所选协议、Images 请求格式和 Gemini 模型 ID 决定比例与分辨率选项。每个呈现给用户的合法选项都能通过对应分支预检并产生规定的请求语义。前端联动 SHALL 读取固定 SDK 实际导出的节点定义结构（`nodeData.input.required.<控件 id>[1]`）并按官方 ComboWidget 的 `options.values` 结构写入比例和分辨率选项。

#### Scenario: Switch protocol and restore workflow

- **WHEN** 切换协议、切换 Images 请求格式或重新加载已有工作流
- **THEN** 保留原字段 ID、类型、控件位置、连线、提示词、模型、地址及仍适用的值。联动仅影响当前节点，不写用户工作流文件，不发送生成、上传、查询或下载请求
- **AND** 新分支不能使用的比例保留用户原值并提示重新选择，禁止静默改成 auto 或其他比例后提交。外部 API 输入与画布走相同的有效值校验，非法值在上传前被拒绝

#### Scenario: Frontend binding against the real node definition

- **WHEN** 以固定 SDK `GET_NODE_INFO_V1` 的实际输出触发节点创建事件，比例控件按官方 ComboWidget 结构持有 `options.values`
- **THEN** 协议控件绑定回调，比例选项被子集化为当前分支的比例集合且当前合法值保持不变。协议子控件在主控件之后创建、或工作流重载时，联动重新应用；多实例互不影响

#### Scenario: Ratios for all five request variants

- **WHEN** 在任一分支选择 4:5，或在 GPT Image 2 选择 1:3、3:1
- **THEN** 节点通过本地预检。Gemini 写入 imageConfig，Images 通用写入 aspect_ratio，GPT Image 2 产生对应的明确像素尺寸，Chat 另发比例约束段，RunningHub 写入 aspectRatio
- **AND** 保留各分支有效比例，RunningHub 的 auto 不指定比例。Gemini 专有极端比例不得显示在其他分支。GPT Image 2 的固定比例不能退化为 size=auto

#### Scenario: Inactive values from an existing workflow

- **WHEN** 切出 Gemini 后旧工作流仍带 google_search=true，或 Chat 仍带先前的分辨率
- **THEN** 非 Gemini 分支不显示搜索控件，不发送搜索字段，不报告搜索费用。Chat 不显示或使用分辨率。忽略非活动分支的残留值，不让这些值覆盖当前选项
- **AND** Gemini 仅在显式开启时提交搜索。Images 通用不发送 GPT 质量或审核字段。RunningHub 只读本分支画质

#### Scenario: Dynamic child replacement

- **WHEN** 切到 Images 后宿主同步替换请求格式控件，或重载后子控件对象变化
- **THEN** 无需依赖宿主提供 onWidgetAdded。当前控件能切换通用和 GPT 比例，非法旧比例在画布有可见提示，重选合法值时提示立即消失。非活动顶层控件的残留值不参与业务校验
- **AND** 比例待重选时保留原值和宿主序列化方式。重选有效比例或重载有效值后，恢复控件原有标签

#### Scenario: Gemini model options

- **WHEN** Gemini 原生协议收到去除首尾空白的模型 ID
- **THEN** `gemini_3_pro`、`gemini-3-pro-image` 及后者的 `-preview` 版本支持 1:1、2:3、3:2、3:4、4:3、4:5、5:4、9:16、16:9、21:9 和 1K、2K、4K
- **AND** `gemini_3.1_flash`、`gemini-3.1-flash-image` 及后者的 `-preview` 版本、`gemini-nano-banana-2.1`、`gemini-nano-banana-3` 和未识别的自定义模型在上述范围基础上均支持 1:4、4:1、1:8、8:1。仅上述 Flash 另支持 512，仅 `gemini-nano-banana-3` 另支持 8K
- **AND** 保留请求模型 ID，使用 imageConfig.imageSize 字符串传档位，固定比例原样传 aspectRatio，auto 省略该字段。默认 2K 不变，其他协议不增加档位

#### Scenario: Switch or wire a Gemini model

- **WHEN** 编辑模型、切换协议、重载工作流或连接模型输入
- **THEN** 两个控件按直填模型更新，模型由连线提供时展示 Gemini 并集。无效旧值保留并提示重选，重新有效时恢复原标签。联动不发请求
- **AND** 后端按实际输入校验直填、连线与 API，比例或分辨率无效时指出对应字段，零上传、零生成，不自动替换
