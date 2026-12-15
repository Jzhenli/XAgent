import { defineComponent as $, computed as V, ref as Q, watch as W, onMounted as Y, openBlock as r, createElementBlock as h, Fragment as N, renderList as B, createElementVNode as u, toDisplayString as v, unref as o, createVNode as f, createCommentVNode as D, createBlock as k } from "vue";
import { t as l, b as y, a as S, c as Z, s as I, d as x, e as ee, f as ne } from "./index-sR0lq0O2.mjs";
import { XIconCpnt as oe, SelectSingle as L } from "@x-plateform-mono/common";
import { g as ae } from "./http-Dp9t8gnt.mjs";
const te = { class: "point-bindings-render" }, le = { class: "binding-item-header" }, ie = { class: "binding-item-title" }, se = { class: "binding-item-body" }, ue = { class: "binding-row" }, re = { class: "binding-row" }, ce = { class: "binding-label" }, pe = { class: "binding-row" }, ge = { class: "binding-label" }, de = { class: "binding-row" }, fe = { class: "binding-label" }, he = { class: "binding-row" }, ve = { class: "binding-row" }, me = {
  key: 1,
  class: "binding-row"
}, Ce = /* @__PURE__ */ $({
  __name: "PointBindingsRender",
  props: {
    value: {}
  },
  emits: ["change"],
  setup(w, { emit: _ }) {
    const g = w, b = _, d = V(() => g.value ?? []), c = Q([]), C = V(
      () => c.value.map((n) => ({ label: n.name, value: n.asset }))
    ), i = V(() => [
      { label: l("开关"), value: "switch" },
      { label: l("数字输入"), value: "number" }
    ]), p = /* @__PURE__ */ new Map();
    W(c, () => p.clear()), Y(() => {
      R();
    });
    function M() {
      return Date.now().toString(36) + Math.random().toString(36).slice(2);
    }
    let P = null;
    function O() {
      return P || (P = ae().then((n) => n?.devices || []).catch((n) => {
        throw P = null, n;
      })), P;
    }
    async function R() {
      try {
        c.value = await O();
      } catch (n) {
        console.error("loadDevices error:", n);
      }
    }
    function T(n) {
      if (!n) return [];
      const a = p.get(n);
      if (a) return a;
      const e = c.value.find((s) => s.asset === n);
      if (!e) return [];
      const t = (e.points || []).map((s) => ({
        label: s.name,
        value: s.name
      }));
      return p.set(n, t), t;
    }
    function E(n, a) {
      return c.value.find((t) => t.asset === n)?.points?.find((t) => t.name === a);
    }
    function F() {
      return {
        mode: "switch",
        onLabel: l("开启"),
        offLabel: l("关闭")
      };
    }
    function G() {
      return {
        deviceId: "",
        deviceName: "",
        type: "",
        pointId: "",
        pointName: "",
        unit: "",
        description: ""
      };
    }
    function m(n, a) {
      b(
        "change",
        d.value.map((e, t) => t === n ? a(e) : e)
      );
    }
    function q() {
      b("change", [
        ...d.value,
        {
          id: M(),
          displayName: "",
          pointInfo: G(),
          triggerConfig: F()
        }
      ]);
    }
    function z(n) {
      b("change", d.value.filter((a, e) => e !== n));
    }
    function U(n, a) {
      m(n, (e) => ({
        ...e,
        pointInfo: {
          ...e.pointInfo,
          deviceId: a,
          deviceName: c.value.find((t) => t.asset === a)?.name || "",
          type: c.value.find((t) => t.asset === a)?.plugin.name || "",
          // 切换设备后清空已选点位
          pointId: "",
          pointName: "",
          unit: "",
          description: ""
        }
      }));
    }
    function X(n, a) {
      m(n, (e) => {
        const t = E(e.pointInfo.deviceId, a);
        return {
          ...e,
          pointInfo: {
            ...e.pointInfo,
            pointId: a,
            pointName: t?.name || a,
            unit: t?.unit || "",
            description: t?.description || ""
          }
        };
      });
    }
    function j(n, a) {
      m(n, (e) => ({ ...e, displayName: a }));
    }
    function A(n, a) {
      m(n, (e) => ({
        ...e,
        triggerConfig: a === "switch" ? { mode: "switch", onLabel: l("开启"), offLabel: l("关闭") } : { mode: "number", label: l("数值") }
      }));
    }
    function H(n, a) {
      m(
        n,
        (e) => e.triggerConfig?.mode === "switch" ? { ...e, triggerConfig: { ...e.triggerConfig, onLabel: a } } : e
      );
    }
    function J(n, a) {
      m(
        n,
        (e) => e.triggerConfig?.mode === "switch" ? { ...e, triggerConfig: { ...e.triggerConfig, offLabel: a } } : e
      );
    }
    function K(n, a) {
      m(
        n,
        (e) => e.triggerConfig?.mode === "number" ? { ...e, triggerConfig: { ...e.triggerConfig, label: a } } : e
      );
    }
    return (n, a) => (r(), h("div", te, [
      (r(!0), h(N, null, B(d.value, (e, t) => (r(), h("div", {
        key: e.id,
        class: "binding-item"
      }, [
        u("div", le, [
          u("span", ie, v(o(l)("绑定项")) + " " + v(t + 1), 1),
          f(o(oe), {
            name: "delete",
            title: o(l)("删除绑定"),
            size: 18,
            class: "delete-btn",
            onClick: (s) => z(t)
          }, null, 8, ["title", "onClick"])
        ]),
        u("div", se, [
          u("div", ue, [
            f(y, {
              label: o(l)("显示名称"),
              value: e.displayName,
              onChangeValue: (s) => j(t, s)
            }, null, 8, ["label", "value", "onChangeValue"])
          ]),
          u("div", re, [
            u("span", ce, v(o(l)("设备")), 1),
            f(o(L), {
              value: e.pointInfo.deviceId,
              opts: C.value,
              placeholder: o(l)("请选择设备"),
              appendToRoot: !0,
              height: 24,
              onChange: (s) => U(t, s),
              class: "binding-select"
            }, null, 8, ["value", "opts", "placeholder", "onChange"])
          ]),
          u("div", pe, [
            u("span", ge, v(o(l)("点位")), 1),
            f(o(L), {
              value: e.pointInfo.pointId,
              opts: T(e.pointInfo.deviceId),
              placeholder: o(l)("请选择点位"),
              appendToRoot: !0,
              height: 24,
              disabled: !e.pointInfo.deviceId,
              onChange: (s) => X(t, s),
              class: "binding-select"
            }, null, 8, ["value", "opts", "placeholder", "disabled", "onChange"])
          ]),
          u("div", de, [
            u("span", fe, v(o(l)("触发方式")), 1),
            f(o(L), {
              value: e.triggerConfig?.mode || "switch",
              opts: i.value,
              placeholder: o(l)("请选择触发方式"),
              appendToRoot: !0,
              height: 24,
              onChange: (s) => A(t, s),
              class: "binding-select"
            }, null, 8, ["value", "opts", "placeholder", "onChange"])
          ]),
          e.triggerConfig?.mode === "switch" ? (r(), h(N, { key: 0 }, [
            u("div", he, [
              f(y, {
                label: o(l)("开启标签"),
                value: e.triggerConfig?.onLabel || "",
                onChangeValue: (s) => H(t, s)
              }, null, 8, ["label", "value", "onChangeValue"])
            ]),
            u("div", ve, [
              f(y, {
                label: o(l)("关闭标签"),
                value: e.triggerConfig?.offLabel || "",
                onChangeValue: (s) => J(t, s)
              }, null, 8, ["label", "value", "onChangeValue"])
            ])
          ], 64)) : e.triggerConfig?.mode === "number" ? (r(), h("div", me, [
            f(y, {
              label: o(l)("数字标签"),
              value: e.triggerConfig?.label || "",
              onChangeValue: (s) => K(t, s)
            }, null, 8, ["label", "value", "onChangeValue"])
          ])) : D("", !0)
        ])
      ]))), 128)),
      u("div", {
        class: "add-binding-btn",
        onClick: q
      }, [
        u("span", null, "+ " + v(o(l)("添加绑定")), 1)
      ])
    ]));
  }
}), _e = /* @__PURE__ */ S(Ce, [["__scopeId", "data-v-e3cfd609"]]), be = { class: "property-group-panel-title" }, ye = { class: "label" }, Ve = {
  key: 1,
  class: "text-property-row"
}, we = {
  key: 0,
  class: "popup-config-bindings-section"
}, Pe = { class: "popup-config-divider" }, Ie = /* @__PURE__ */ $({
  __name: "PropertyGroupPopupConfig",
  props: {
    group: {},
    optionValues: {},
    updateValue: { type: Function }
  },
  setup(w) {
    const _ = w, g = V(() => _.optionValues?.popupConfig || Z()), b = V(() => _.group.items.filter(
      (c) => c.name === "enablePopup" || !!g.value.enablePopup
    ));
    function d(c, C) {
      _.updateValue("popupConfig", {
        ...g.value,
        [c]: C
      });
    }
    return (c, C) => (r(), h("div", null, [
      u("div", be, [
        u("span", ye, v(o(l)(w.group.group)), 1)
      ]),
      (r(!0), h(N, null, B(b.value, (i) => (r(), h("div", {
        key: i.name,
        class: "property-group-single-line"
      }, [
        i.type === o(I).boolean ? (r(), k(x, {
          key: 0,
          label: o(l)(i.label),
          value: g.value[i.name],
          onChangeValue: (p) => d(i.name, p)
        }, null, 8, ["label", "value", "onChangeValue"])) : i.type === o(I).text ? (r(), h("div", Ve, [
          f(y, {
            label: o(l)(i.label),
            value: g.value[i.name],
            onChangeValue: (p) => d(i.name, p)
          }, null, 8, ["label", "value", "onChangeValue"])
        ])) : i.type === o(I).number ? (r(), k(ee, {
          key: 2,
          label: o(l)(i.label),
          value: g.value[i.name],
          opt: i.opt,
          onChangeValue: (p) => d(i.name, p)
        }, null, 8, ["label", "value", "opt", "onChangeValue"])) : i.type === o(I).color ? (r(), k(ne, {
          key: 3,
          label: o(l)(i.label),
          value: g.value[i.name],
          onChangeValue: (p) => d(i.name, p)
        }, null, 8, ["label", "value", "onChangeValue"])) : D("", !0)
      ]))), 128)),
      g.value.enablePopup ? (r(), h("div", we, [
        u("div", Pe, [
          u("span", null, v(o(l)("点位绑定")), 1)
        ]),
        f(_e, {
          value: g.value.popupPointBindings,
          onChange: C[0] || (C[0] = (i) => d("popupPointBindings", i))
        }, null, 8, ["value"])
      ])) : D("", !0)
    ]));
  }
}), $e = /* @__PURE__ */ S(Ie, [["__scopeId", "data-v-2e8c346b"]]);
export {
  $e as default
};
