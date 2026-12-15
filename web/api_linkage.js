import { app } from "../../scripts/app.js";

// IMG-08 参数联动：比例选项与字段显隐只来自 Schema 的 extra_dict.mediatoolkit（与后端 PROTOCOL_CAPABILITIES 同源）。
// 不写工作流 JSON，不改其他节点；无效旧值只在内存中重置为当前分支首个比例，不触发任何服务请求。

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
    const allRatios = Array.from(ratio.options ?? []);
    const ratioWidget = ratio;
    const linkedFields = new Set(Object.values(linkage.branches).flatMap((formats) => Object.values(formats).flatMap((b) => b.active_fields)));

    function refresh() {
        const branch = currentBranch(linkage, protocol.value, requestFormat?.value ?? "");
        if (!branch) return;
        ratioWidget.options = allRatios.filter((option) => branch.ratios.includes(option));
        if (!ratioWidget.options.includes(ratioWidget.value)) ratioWidget.value = ratioWidget.options[0];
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
    protocol.callback = chain(protocol, protocol.callback);
    if (requestFormat) requestFormat.callback = chain(requestFormat, requestFormat.callback);
    refresh();
    return refresh;
}

app.registerExtension({
    name: "MediaToolkit.ImageApiLinkage",
    nodeCreated(node) {
        if (node.comfyClass !== "MediaToolkit_GenerateImageByAPI") return;
        // extra_dict 随 Schema 平铺进 object_info 的 input 条目，LiteGraph 挂在 nodeData.input。
        const linkage = node.constructor?.nodeData?.input?.api_format?.mediatoolkit;
        if (linkage) createLinkage(node, linkage);
    },
});
