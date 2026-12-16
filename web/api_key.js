import { app } from "../../scripts/app.js";

const MASK_CHARACTER = "•";
const MASK_HEAD = 6;
const MASK_TAIL = 6;

function maskKey(value) {
    const text = String(value ?? "");
    if (!text) return "";
    if (text.length <= MASK_HEAD + MASK_TAIL + 4) return MASK_CHARACTER.repeat(text.length);
    return text.slice(0, MASK_HEAD) + MASK_CHARACTER.repeat(text.length - MASK_HEAD - MASK_TAIL) + text.slice(-MASK_TAIL);
}

function isMasked(value) {
    return value.includes(MASK_CHARACTER);
}

function openKeyEditor(widget, commit, canvas, event) {
    let pasted = false;
    const dialog = canvas.prompt("API Key", widget.value, (value) => {
        if (value != null && (pasted || value !== widget.value)) commit(value);
    }, event, false);
    const input = dialog?.querySelector("input.value");
    if (!input) return;
    input.type = "password";
    input.autocomplete = "off";
    input.addEventListener("paste", () => {
        pasted = true;
        input.select();
    });
}

function bindKeyEditor(widget, commit) {
    // Vue 画布经原生事件绑定打开同一弹窗；只读避免逐字输入把旧遮罩拼进响应式表单。
    widget.options = {
        ...widget.options,
        type: "password",
        autocomplete: "off",
        read_only: true,
        onPaste(event) {
            const text = event.clipboardData?.getData("text/plain");
            if (!text) return;
            event.preventDefault();
            commit(text);
            event.target.value = widget.value;
        },
        onClick(event) {
            openKeyEditor(widget, commit, app.canvas, event);
        },
    };

    // 经典画布在点击时创建编辑框。沿用宿主确认和取消，避免把原文传给 onWidgetChanged。
    widget.onClick = ({ canvas, e }) => openKeyEditor(widget, commit, canvas, e);
}

app.registerExtension({
    name: "MediaToolkit.ImageApiKey",
    nodeCreated(node) {
        if (node.comfyClass !== "MediaToolkit_GenerateImageByAPI") return;
        const widget = node.widgets?.find((w) => w.name === "api_key");
        if (!widget) return;

        const initial = widget.value;
        // 保留宿主控件的响应式状态同步，只将遮罩写回原 setter。
        let owner = widget;
        while (owner && !Object.hasOwn(owner, "value")) owner = Object.getPrototypeOf(owner);
        const originalSetter = owner && Object.getOwnPropertyDescriptor(owner, "value").set;
        let secret = "";
        let display = "";

        function writeDisplay(next) {
            display = next;
            originalSetter?.call(widget, next);
        }

        function commit(input) {
            const value = String(input ?? "").trim();
            if (!value) {
                secret = "";
                writeDisplay("");
                return;
            }
            // 遮罩不是可用密钥：交给宿主按节点 ID 从进程内存记录恢复，或提示重填。
            secret = value;
            writeDisplay(isMasked(value) ? value : maskKey(value));
        }

        bindKeyEditor(widget, commit);
        Object.defineProperty(widget, "value", {
            configurable: true,
            enumerable: true,
            get: () => display,
            set(input) {
                if (input !== display) commit(input);
            },
        });
        commit(initial);
        widget.serializeValue = () => secret;
    },
});
