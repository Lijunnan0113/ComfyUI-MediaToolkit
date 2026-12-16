import { app } from "../../scripts/app.js";

// V3 每次切换分支都可能重建子控件。只持有本节点的绑定记录，不缓存子控件引用。
export function createLinkage(node, linkage) {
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

    function refresh() {
        const protocol = widget("api_format");
        const format = widget("api_format.request_format");
        const ratio = widget(linkage.aspect_ratios_key);
        bind(protocol);
        bind(format);
        bind(ratio);
        if (!protocol || !ratio) return;
        const formats = linkage.branches[protocol.value];
        const branch = formats?.[format?.value] ?? formats?.[""];
        if (!branch) return;

        // 保留控件原始值、类型、序列化方法与其余 options。后端独立校验 API 直传值。
        ratio.options = { ...ratio.options, values: [...branch.ratios] };
        if (!labels.has(ratio)) labels.set(ratio, ratio.label);
        if (branch.ratios.includes(ratio.value)) {
            delete ratio.__mtkPendingReselect;
            ratio.label = labels.get(ratio);
        } else {
            ratio.__mtkPendingReselect = true;
            ratio.label = "画面比例（请重新选择）";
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
    after(node, "onWidgetChanged", (name) => {
        if (["api_format", "api_format.request_format", linkage.aspect_ratios_key].includes(name)) refresh();
    });
    refresh();
}

app.registerExtension({
    name: "MediaToolkit.ImageApiLinkage",
    nodeCreated(node) {
        if (node.comfyClass !== "MediaToolkit_GenerateImageByAPI") return;
        const linkage = node.constructor?.nodeData?.input?.required?.api_format?.[1]?.mediatoolkit;
        if (linkage) createLinkage(node, linkage);
    },
});
