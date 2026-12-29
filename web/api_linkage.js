import { app } from "../../scripts/app.js";

// V3 每次切换分支都可能重建子控件。只持有本节点的绑定记录，不缓存子控件引用。
function createLinkage(node, linkage, allResolutions) {
    const widget = (name) => node.widgets?.find((w) => w.name === name);
    const controls = new WeakSet();
    const labels = new WeakMap();
    const hidden = new WeakSet();
    const linkedFields = new Set(Object.values(linkage.branches).flatMap((formats) =>
        Object.values(formats).flatMap((branch) => branch.active_fields)
    ));

    function after(target, key, update) {
        const original = target[key];
        target[key] = function (...args) {
            const result = original?.apply(this, args);
            update(...args);
            return result;
        };
    }

    function bind(field) {
        if (!field || controls.has(field)) return;
        controls.add(field);
        after(field, "callback", refresh);
    }

    function updateOptions(field, values, label, autoHint) {
        if (!field) return;
        // 保留控件原始值、类型、序列化方法与其余 options。后端独立校验 API 直传值。
        field.options = { ...field.options, values: [...values] };
        if (!labels.has(field)) labels.set(field, field.label);
        if (!values.includes(field.value)) field.label = `${label}（请重新选择）`;
        else if (field.value === "auto") field.label = `${label}（${autoHint}）`;
        else field.label = labels.get(field);
    }

    function refresh() {
        const protocol = widget("api_format");
        const format = widget("api_format.request_format");
        const ratio = widget(linkage.aspect_ratios_key);
        const model = widget("model");
        const resolution = widget("resolution");
        bind(model);
        bind(resolution);
        bind(protocol);
        bind(format);
        bind(ratio);
        if (!protocol) return;
        const formats = linkage.branches[protocol.value];
        if (!formats) return;
        // Images 子控件延迟创建时，先使用 Schema 中的首个格式。
        const branch = formats[format?.value] ?? Object.values(formats)[0];

        const linked = branch.models && node.inputs?.some(i => i.name === "model" && i.link != null);
        const id = typeof model?.value === "string" ? model.value.trim() : "";
        const options = linked ? { resolutions: allResolutions } : branch.models?.[id];
        updateOptions(ratio, options?.ratios ?? branch.ratios, "画面比例", branch.auto_hint);
        if (branch.active_fields.includes("resolution")) {
            updateOptions(resolution, options?.resolutions ?? branch.resolutions, "分辨率");
        }

        for (const field of node.widgets) {
            const key = field.name?.split(".").at(-1);
            if (!linkedFields.has(key)) continue;
            if (!branch.active_fields.includes(key)) {
                if (!field.hidden) {
                    hidden.add(field);
                    field.hidden = true;
                }
            } else if (hidden.delete(field)) {
                field.hidden = false;
            }
        }
        node.setDirtyCanvas?.(true, true);
    }

    after(node, "onConfigure", refresh);
    after(node, "onConnectionsChange", refresh);
    after(node, "onWidgetChanged", (name) => {
        if (["api_format", "api_format.request_format", "model", "resolution", linkage.aspect_ratios_key].includes(name)) refresh();
    });
    refresh();
}

app.registerExtension({
    name: "MediaToolkit.ImageApiLinkage",
    nodeCreated(node) {
        if (node.comfyClass !== "MediaToolkit_GenerateImageByAPI") return;
        const inputs = node.constructor?.nodeData?.input?.required;
        const linkage = inputs?.api_format?.[1]?.mediatoolkit;
        if (linkage) createLinkage(node, linkage, inputs.resolution[1].options);
    },
});
