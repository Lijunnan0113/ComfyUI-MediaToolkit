import { app } from "../../scripts/app.js";

// IMG-08 参数联动：比例选项与字段显隐只来自 Schema 的 extra_dict.mediatoolkit（与后端 PROTOCOL_CAPABILITIES 同源）。
// 元数据经固定 SDK 的节点定义结构读取：nodeData.input.required.api_format[1].mediatoolkit（GET_NODE_INFO 的扁平形态）。
// 比例控件按官方 ComboWidget 结构持有 options.values。不写工作流 JSON，不触发任何服务请求。
// 切换到当前值不适用的分支时保留用户原值并标记待重选（服务端预检拒绝），禁止静默改为 auto 或其他比例。

export function currentBranch(linkage, apiFormat, requestFormat) {
    const formats = linkage.branches[apiFormat] ?? {};
    return formats[requestFormat] ?? formats[""] ?? null;
}

export function createLinkage(node, linkage) {
    const widget = (name) => node.widgets?.find((w) => w.name === name);
    const protocol = widget("api_format");
    const ratio = widget(linkage.aspect_ratios_key);
    if (!protocol || !ratio) return null;
    const requestFormat = widget("api_format.request_format");
    // 官方 ComboWidget：options.values 为数组；裸数组 options 作为旧式形态同样识别。
    const rawOptions = ratio.options ?? {};
    const allRatios = Array.isArray(rawOptions) ? Array.from(rawOptions) : Array.from(rawOptions.values ?? []);
    const ratioWidget = ratio;
    const linkedFields = new Set(Object.values(linkage.branches).flatMap((formats) => Object.values(formats).flatMap((b) => b.active_fields)));

    function markPendingReselect() {
        ratioWidget.__mtkPendingReselect = true;
        if (!ratioWidget.serializeValueGuarded) {
            const originalSerialize = ratioWidget.serializeValue;
            // 序列化守卫：无效值原样提交，由服务端预检拒绝并提示重新选择；不改写用户选择。
            ratioWidget.serializeValue = function (...args) {
                return originalSerialize ? originalSerialize.apply(this, args) : this.value;
            };
            ratioWidget.serializeValueGuarded = true;
        }
        console.warn("[MediaToolkit] 画面比例在当前协议分支不可用，请重新选择；提交时服务端将拒绝。");
    }

    function refresh() {
        // 每次刷新时重新查找：request_format 可能是 nodeCreated 之后才挂上的延迟子控件。
        const branch = currentBranch(linkage, protocol.value, widget("api_format.request_format")?.value ?? "");
        if (!branch) return;
        const values = allRatios.filter((option) => branch.ratios.includes(option));
        if (Array.isArray(rawOptions)) {
            ratioWidget.options = values;
        } else {
            ratioWidget.options = { ...(rawOptions ?? {}), values };
        }
        delete ratioWidget.__mtkPendingReselect;
        if (!values.includes(ratioWidget.value)) markPendingReselect();
        for (const field of node.widgets ?? []) {
            // 顶层控件按原名匹配；协议子控件按末段匹配（如 api_format.request_format.quality → quality）。
            const segments = field.name.split(".");
            const key = segments.length > 1 ? segments[segments.length - 1] : field.name;
            if (field.name === "api_format" || !linkedFields.has(key)) continue;
            const visible = branch.active_fields.includes(key);
            if (field.type !== "hidden") field.__mtkType = field.type;
            field.type = visible ? field.__mtkType : "hidden";
            field.computeSize?.();
        }
    }

    const chain = (w, previous) => function (...args) {
        previous?.apply(this, args);
        refresh();
    };
    const linkProtocolWidget = (field) => {
        if (!field || field.__mtkLinked) return;
        field.callback = chain(field, field.callback);
        field.__mtkLinked = true;
    };
    linkProtocolWidget(protocol);
    linkProtocolWidget(requestFormat);
    // 子控件在主控件之后创建（nodeCreated 时可能尚未挂齐）：绑定回调并重新应用显隐。
    const previousWidgetAdded = node.onWidgetAdded;
    node.onWidgetAdded = function (name, ...args) {
        previousWidgetAdded?.apply(this, [name, ...args]);
        if (name === "aspect_ratio" || name.startsWith("api_format")) {
            linkProtocolWidget(widget(name));
            refresh();
        }
    };
    // 工作流重载（configure 恢复序列化值）后重新应用。
    const previousConfigure = node.onConfigure;
    node.onConfigure = function (...args) {
        previousConfigure?.apply(this, args);
        refresh();
    };
    refresh();
    return refresh;
}

app.registerExtension({
    name: "MediaToolkit.ImageApiLinkage",
    nodeCreated(node) {
        if (node.comfyClass !== "MediaToolkit_GenerateImageByAPI") return;
        // 固定 SDK GET_NODE_INFO_V1 的扁平形态：required.api_format = ["COMBO", {values, mediatoolkit, ...}]。
        const linkage = node.constructor?.nodeData?.input?.required?.api_format?.[1]?.mediatoolkit;
        if (linkage) createLinkage(node, linkage);
    },
});
