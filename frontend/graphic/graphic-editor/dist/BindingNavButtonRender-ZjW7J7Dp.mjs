import { defineComponent as R, reactive as U, watch as k, ref as g, computed as A, onMounted as I, openBlock as i, createElementBlock as d, createElementVNode as s, toDisplayString as r, unref as n, createVNode as h, createCommentVNode as f } from "vue";
import { SelectSingle as j } from "@x-plateform-mono/common";
import { l as V } from "./http-BEwYTZjW.mjs";
import { t as l, a as O } from "./index-_6SoGUW0.mjs";
const T = { class: "binding-nav-button-render" }, L = { class: "row-label" }, S = { class: "label" }, $ = { class: "row-field" }, E = { class: "field-label" }, D = {
  key: 0,
  class: "row-field"
}, J = { class: "field-label" }, q = ["value", "placeholder"], z = {
  key: 1,
  class: "row-field"
}, F = { class: "field-label" }, G = {
  key: 2,
  class: "hint-text"
}, H = {
  key: 3,
  class: "hint-text"
}, K = /* @__PURE__ */ R({
  __name: "BindingNavButtonRender",
  props: {
    label: {},
    value: {},
    opt: {}
  },
  emits: ["changeValue"],
  setup(_, { emit: y }) {
    const b = _, M = y, p = {
      jumpMode: "url",
      targetUrl: "",
      targetProjectId: "",
      targetProjectName: "",
      targetProjectType: ""
    }, t = U({ ...p });
    k(() => b.value, (e) => {
      e ? Object.assign(t, p, e) : Object.assign(t, p);
    }, { immediate: !0, deep: !0 });
    function m() {
      M("changeValue", { ...t });
    }
    const N = [
      { value: "url", label: l("URL跳转") },
      { value: "project", label: l("项目跳转") }
    ];
    function P(e) {
      t.jumpMode = e === "project" ? "project" : "url", m();
    }
    function x(e) {
      t.targetUrl = e.target.value, m();
    }
    const a = g([]), u = g(!1), w = A(() => a.value.map((e) => {
      const o = e.name || e.panelName || e.id, c = o.includes("|") ? o.slice(o.indexOf("|") + 1) : o, v = e.type ? ` [${e.type}]` : "";
      return {
        value: e.id,
        label: `${c}${v}`
      };
    }));
    async function B() {
      u.value = !0;
      try {
        const e = await V();
        Array.isArray(e) ? a.value = e : e && Array.isArray(e.items) ? a.value = e.items : e && Array.isArray(e.data) ? a.value = e.data : a.value = [];
      } catch {
        a.value = [];
      } finally {
        u.value = !1;
      }
    }
    function C(e) {
      const o = String(e || "");
      t.targetProjectId = o;
      const c = a.value.find((v) => v.id === o);
      t.targetProjectName = c?.name || c?.panelName || "", t.targetProjectType = c?.type || "", m();
    }
    return I(() => {
      B();
    }), (e, o) => (i(), d("div", T, [
      s("div", L, [
        s("span", S, r(_.label), 1)
      ]),
      s("div", $, [
        s("span", E, r(n(l)("跳转模式")), 1),
        h(n(j), {
          opts: N,
          appendToRoot: !0,
          value: t.jumpMode,
          onChange: P
        }, null, 8, ["value"])
      ]),
      t.jumpMode === "url" ? (i(), d("div", D, [
        s("span", J, r(n(l)("目标URL")), 1),
        s("input", {
          class: "text-input",
          type: "text",
          value: t.targetUrl,
          placeholder: n(l)("请输入目标URL"),
          onInput: x
        }, null, 40, q)
      ])) : f("", !0),
      t.jumpMode === "project" ? (i(), d("div", z, [
        s("span", F, r(n(l)("目标项目")), 1),
        h(n(j), {
          opts: w.value,
          appendToRoot: !0,
          value: t.targetProjectId,
          disabled: u.value,
          onChange: C
        }, null, 8, ["opts", "value", "disabled"])
      ])) : f("", !0),
      t.jumpMode === "project" && u.value ? (i(), d("div", G, r(n(l)("加载中")) + "... ", 1)) : t.jumpMode === "project" && a.value.length === 0 ? (i(), d("div", H, r(n(l)("暂无项目")), 1)) : f("", !0)
    ]));
  }
}), Z = /* @__PURE__ */ O(K, [["__scopeId", "data-v-5d4587cf"]]);
export {
  Z as default
};
