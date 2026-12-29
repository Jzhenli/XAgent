import { defineComponent as j, ref as y, watch as L, computed as G, openBlock as w, createElementBlock as D, Fragment as H, createElementVNode as t, createTextVNode as F, toDisplayString as c, createVNode as v, unref as n, withCtx as V, withModifiers as oe, withDirectives as le, vModelText as se, reactive as J, onMounted as Q, createBlock as T, createCommentVNode as P, normalizeStyle as ue, onUnmounted as de, renderList as re } from "vue";
import { t as o, _ as W, a as pe, p as U, s as z, g as N, B as ce } from "./index-_6SoGUW0.mjs";
import { XIconCpnt as E, PopupModal as O, HeaderFooterPanel as K, CheckboxCpnt as Y, SelectSingle as X } from "@x-plateform-mono/common";
import { g as ge } from "./http-BEwYTZjW.mjs";
import ve from "./BindingNavButtonRender-ZjW7J7Dp.mjs";
const fe = { class: "binding-value-property-render-item" }, me = { class: "animation-setting-section" }, he = { style: { position: "relative", "min-height": "32px", display: "flex", "justify-content": "space-between" } }, ye = ["innerHTML"], be = { style: { width: "600px", height: "600px" } }, Ce = { class: "default-animation-rule-info" }, xe = { class: "default-footer-content" }, we = { style: { width: "560px", height: "480px", position: "relative" } }, Ve = { style: { position: "absolute", inset: "0 12px" } }, ke = { style: { width: "640px", height: "704px", position: "relative" } }, Be = /* @__PURE__ */ j({
  __name: "BindingExpressionRender",
  props: {
    label: {},
    value: {}
  },
  emits: ["changeValue"],
  setup(s, { emit: $ }) {
    const p = s, C = $, m = y(!1);
    L(() => m.value, (l) => {
      sessionStorage.setItem("graphic-editor-panel-status", `${l}`);
    });
    const x = G(() => "<p>" + (p.value?.expression?.replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll(" ", "&nbsp;").replaceAll(`
`, "</p><p>") || "") + "</p>"), A = [
      { name: "state1", label: o("状态1") },
      { name: "state2", label: o("状态2") },
      { name: "state3", label: o("状态3") },
      { name: "state4", label: o("状态4") },
      { name: "state5", label: o("状态5") }
    ], d = y(!1);
    L(() => d.value, (l) => {
      sessionStorage.setItem("graphic-editor-panel-status", `${l}`);
    });
    const r = y(!1);
    L(() => r.value, (l) => {
      sessionStorage.setItem("graphic-editor-panel-status", `${l}`);
    });
    const b = y(p.value?.expression || "");
    function f() {
      b.value = p.value?.expression || "", r.value = !0;
    }
    function S(l) {
      C("changeValue", {
        expression: p.value?.expression,
        animationConfig: l
      }), d.value = !1;
    }
    function k() {
      C("changeValue", {
        expression: b.value,
        animationConfig: p.value?.animationConfig
      }), r.value = !1;
    }
    return (l, e) => (w(), D(H, null, [
      t("div", fe, [
        t("div", me, [
          t("span", null, [
            F(c(s.label) + " ", 1),
            v(n(E), {
              name: "unknownCircle",
              title: n(o)("表达式值对应状态设置"),
              size: 20,
              style: { margin: "8px 0", cursor: "pointer" },
              onClick: e[0] || (e[0] = (i) => m.value = !0)
            }, null, 8, ["title"])
          ]),
          v(n(E), {
            title: n(o)("点位值对应状态设置"),
            name: "film",
            size: 24,
            onClick: e[1] || (e[1] = (i) => d.value = !0),
            style: { cursor: "pointer" }
          }, null, 8, ["title"])
        ]),
        t("div", he, [
          t("span", {
            class: "expression-content-section",
            style: { display: "inline-block", width: "85%", "word-break": "break-all" },
            innerHTML: x.value
          }, null, 8, ye),
          t("button", {
            onClick: f,
            class: "btn-main",
            style: { position: "absolute", top: "4px", right: "0", height: "24px", "line-height": "24px" }
          }, c(n(o)("编辑")), 1)
        ])
      ]),
      v(n(O), { show: m.value }, {
        default: V(() => [
          t("div", be, [
            v(n(K), {
              title: n(o)("表达式编辑说明"),
              closeBtn: !0,
              onClose: e[3] || (e[3] = (i) => m.value = !1)
            }, {
              footer: V(() => [
                t("div", xe, [
                  t("button", {
                    class: "btn-main",
                    onClick: e[2] || (e[2] = (i) => m.value = !1)
                  }, c(n(o)("关闭")), 1)
                ])
              ]),
              default: V(() => [
                t("div", Ce, [
                  t("p", null, c(n(o)("1. 绑定点位初始值默认为0。")), 1),
                  t("p", null, c(n(o)("2. 表达式计算过程中发生错误时结果设置为-1。")), 1),
                  t("p", null, c(n(o)("3. 使用最后一个表达式作为值。")), 1)
                ])
              ]),
              _: 1
            }, 8, ["title"])
          ])
        ]),
        _: 1
      }, 8, ["show"]),
      v(n(O), { show: r.value }, {
        default: V(() => [
          t("div", we, [
            v(n(K), {
              onKeydown: e[5] || (e[5] = oe(() => {
              }, ["stop"])),
              title: n(o)("表达式 - 计算结果为一个模拟量值"),
              closeBtn: !0,
              onClose: e[6] || (e[6] = (i) => r.value = !1),
              onCancel: e[7] || (e[7] = (i) => r.value = !1),
              onConfirm: k
            }, {
              default: V(() => [
                t("div", Ve, [
                  le(t("textarea", {
                    style: { position: "absolute", left: "0", right: "0", top: "0", bottom: "0", border: "0", resize: "none", outline: "none" },
                    "onUpdate:modelValue": e[4] || (e[4] = (i) => b.value = i)
                  }, null, 512), [
                    [se, b.value]
                  ])
                ])
              ]),
              _: 1
            }, 8, ["title"])
          ])
        ]),
        _: 1
      }, 8, ["show"]),
      v(n(O), { show: d.value }, {
        default: V(() => [
          t("div", ke, [
            v(W, {
              animationStates: A,
              animationConf: s.value?.animationConfig,
              onOnCancel: e[8] || (e[8] = (i) => d.value = !1),
              onOnConfirm: S
            }, null, 8, ["animationConf"])
          ])
        ]),
        _: 1
      }, 8, ["show"])
    ], 64));
  }
}), $e = { style: { display: "flex", "align-items": "center" } }, Ie = { style: { width: "50%" } }, Se = { class: "bind-data" }, _e = { style: { display: "flex", "justify-content": "flex-start", "align-items": "center", "flex-direction": "column" } }, Ne = { style: { flex: "1 1 0%", padding: "0 8px", "line-height": "32px" } }, Pe = { style: { display: "flex", "justify-content": "flex-end", "align-items": "flex-start", gap: "20px" } }, Ae = { style: { display: "flex", "align-items": "center", "flex-direction": "column", gap: "8px" } }, De = { style: { width: "640px", height: "704px", position: "relative" } }, Te = /* @__PURE__ */ j({
  __name: "BindingXplayRender",
  props: {
    label: {},
    value: {},
    id: {},
    checked: { type: Boolean },
    opt: {}
  },
  emits: ["changeValue", "changeCheck"],
  setup(s, { emit: $ }) {
    const p = s, C = $, x = J({ ...{ createBindingShape: !0, animationAvail: !1 }, ...p.opt }), A = y([]), d = y([]), r = y(""), b = y(""), f = y(""), S = y([]), k = G(() => p.value?.bindingList?.[0] || null);
    Q(async () => {
      if (k.value) {
        console.info("currentBinding", k.value);
        const a = k.value.pointRef.split(",");
        r.value = a[0] || "", f.value = a[1] || "", b.value = k.value.pointName;
      }
      await l(), r.value && e(r.value);
    });
    const l = async () => {
      try {
        const a = await ge();
        if (a.count === 0) {
          console.warn("Non-OK response status:", a.status);
          return;
        }
        S.value = a.devices, A.value = a.devices.map((g) => ({
          label: g.name,
          value: g.asset
        }));
      } catch (a) {
        console.log("readDevices", a);
      }
    }, e = async (a) => {
      if (!a) return;
      const g = S.value.find((B) => B.asset === a);
      g && (d.value = g.points.map((B) => ({
        label: B.name,
        value: B.name,
        unit: B.unit,
        description: B.description,
        device_type: g.plugin.name
      })));
    }, i = () => {
      r.value = "", f.value = "", b.value = "", d.value = [], C("changeValue", {
        bindingList: [],
        animationConfig: p.value?.animationConfig
      });
    }, u = (a) => {
      r.value = a, f.value = "", b.value = "", d.value = [];
    }, h = (a) => {
      f.value = a, b.value = a;
      const g = d.value.find(
        (ae) => ae.value === a
      );
      let B = g?.unit || "", ne = g?.description || "", te = g?.device_type || "", ie = {
        cpntId: R(),
        bindingType: "point",
        pointRef: r.value + "," + a + "," + te + "," + B + "," + ne,
        pointName: b.value,
        pointType: "Analog",
        valueType: "analog",
        range: {}
      };
      C("changeValue", {
        bindingList: [ie],
        animationConfig: p.value?.animationConfig
      });
    };
    L(
      r,
      (a) => {
        console.log("deviceID changed", a), a && e(a);
      },
      { immediate: !0 }
    );
    let I = 0, M = 0;
    function R() {
      const a = Date.now();
      a === I ? M++ : (M = 0, I = a);
      const g = Math.floor(Math.random() * 1e3);
      return a * 1e3 + g + M;
    }
    function q() {
      x.createBindingShape && !p.opt?.disabled && C("changeCheck");
    }
    const _ = y(!1);
    function Z() {
      p.opt && p.opt.animationAvail && !p.opt.disabled && (_.value = !0);
    }
    function ee(a) {
      console.info("confirmAnimationConfig", a), C("changeValue", {
        bindingList: p.value?.bindingList,
        animationConfig: a
      }), _.value = !1;
    }
    return L(
      () => _.value,
      (a) => {
        sessionStorage.setItem("graphic-editor-panel-status", `${a}`);
      }
    ), (a, g) => (w(), D(H, null, [
      t("div", $e, [
        t("div", Ie, [
          x.createBindingShape ? (w(), T(n(Y), {
            key: 0,
            label: n(o)("显示数值标签"),
            checked: s.checked,
            onChange: q,
            disabled: s.opt?.disabled
          }, null, 8, ["label", "checked", "disabled"])) : P("", !0)
        ]),
        v(n(E), {
          name: "film",
          title: n(o)("点位值对应状态设置"),
          disabled: !x.animationAvail || !!s.opt?.disabled,
          size: 24,
          style: ue({
            cursor: !x.animationAvail || s.opt?.disabled ? "default" : "pointer"
          }),
          onClick: Z
        }, null, 8, ["title", "disabled", "style"])
      ]),
      t("div", Se, [
        t("div", _e, [
          t("span", Ne, c(s.label), 1)
        ]),
        t("div", Pe, [
          t("div", Ae, [
            v(n(X), {
              value: r.value,
              opts: A.value,
              appendToRoot: !0,
              placeholder: n(o)("请选择一个设备！"),
              onChange: u,
              class: "bind-data-item"
            }, null, 8, ["value", "opts", "placeholder"]),
            v(n(X), {
              value: f.value,
              opts: d.value,
              appendToRoot: !0,
              placeholder: n(o)("请选择一个点位"),
              onChange: h,
              class: "bind-data-item"
            }, null, 8, ["value", "opts", "placeholder"])
          ]),
          v(n(E), {
            name: "delete",
            title: n(o)("清除绑定内容"),
            size: 24,
            style: { cursor: "pointer", "padding-top": "4px" },
            onClick: i
          }, null, 8, ["title"])
        ])
      ]),
      g[1] || (g[1] = t("div", { class: "bind-data" }, [
        t("span", { style: { flex: "1 1 0%", padding: "0 8px" } })
      ], -1)),
      s.opt?.animationAvail ? (w(), T(n(O), {
        key: 0,
        show: _.value
      }, {
        default: V(() => [
          t("div", De, [
            v(W, {
              animationStates: s.opt.animationStates,
              animationConf: s.value?.animationConfig,
              onOnCancel: g[0] || (g[0] = (B) => _.value = !1),
              onOnConfirm: ee
            }, null, 8, ["animationStates", "animationConf"])
          ])
        ]),
        _: 1
      }, 8, ["show"])) : P("", !0)
    ], 64));
  }
}), Le = /* @__PURE__ */ pe(Te, [["__scopeId", "data-v-63de499a"]]), Ee = { class: "property-group-panel-title" }, Me = { class: "label" }, Oe = {
  key: 0,
  class: "binding-property-display-all"
}, Re = { style: { width: "600px", height: "600px" } }, ze = { class: "default-animation-rule-info" }, qe = { style: { "font-weight": "bold" } }, Ue = { class: "default-animation-rule-info" }, Fe = { style: { "font-weight": "bold" } }, Ke = { class: "default-footer-content" }, Qe = /* @__PURE__ */ j({
  __name: "PropertyGroupBinding",
  props: {
    group: {},
    optionValues: {},
    updateValue: { type: Function }
  },
  setup(s) {
    const $ = s, p = y(!1), C = y(!1), m = J(/* @__PURE__ */ new Map()), x = y(!1);
    L(() => x.value, (l) => {
      sessionStorage.setItem("graphic-editor-panel-status", `${l}`);
    });
    function A() {
      C.value ? f.forEach((l) => r(l)) : f.forEach((l) => {
        const e = l.name;
        m.get(e) || r(l);
      });
    }
    let d = [];
    function r(l) {
      const e = l.name, i = !!m.get(e), u = N.activeItem;
      if (i) {
        const h = d.filter((I) => I.options.propName === e)[0];
        u.off("updateValueBinding." + e), N.removeItem(h);
      } else {
        const h = new ce({
          parentUqId: $.optionValues.uqId,
          propName: e,
          propLabel: l.label
        });
        h.postConstruct(), N.addItem(h);
        const I = h.options.uqId, M = u.addChildrenBinding(I), R = u.getShapeTopLeft(), q = { x: R.x, y: R.y - (M + 1) * 36 };
        h.set("center", q), h.set("bindingValue", u.options[e]), u.on("updateValueBinding." + e, (_) => {
          h.set("bindingValue", _);
        });
      }
      d = k($.optionValues.uqId), C.value = f.length === d.length, m.set(e, !m.get(e));
    }
    function b(l) {
      const e = l.name, i = !!m.get(e), u = N.activeItem;
      if (i) {
        const h = d.filter((I) => I.options.propName === e)[0];
        u.off("updateValueBinding." + e), N.removeItem(h);
      }
      S();
    }
    let f = [];
    function S() {
      if (f = $.group.items.filter((e) => {
        const i = e.type === z.bindingValue, u = e.opt && e.opt.createBindingShape !== void 0 && !e.opt.createBindingShape, h = e.opt && e.opt.disabled;
        return i && !u && !h;
      }), f.length === 0)
        return;
      p.value = f.length > 1, d = k($.optionValues.uqId);
      const l = N.activeItem;
      l && (d.forEach((e) => {
        const i = e.options.propName;
        m.set(i, !0), l.off("updateValueBinding." + i), l.on("updateValueBinding." + i, (u) => {
          e.set("bindingValue", u);
        });
      }), C.value = f.length === d.length);
    }
    Q(() => {
      S(), U.on("bindingPropertyToggleDisable", b);
    }), de(() => {
      U.off("bindingPropertyToggleDisable", b);
    });
    function k(l) {
      return N.currLayer.findBindingItems(l);
    }
    return (l, e) => (w(), D("div", null, [
      t("div", Ee, [
        t("span", Me, c(s.group.group), 1),
        s.group.opt?.hideInfoIcon ? P("", !0) : (w(), T(n(E), {
          key: 0,
          name: "unknownCircle",
          size: 24,
          title: n(o)("默认状态匹配规则说明"),
          style: { cursor: "pointer" },
          onClick: e[0] || (e[0] = (i) => x.value = !0)
        }, null, 8, ["title"]))
      ]),
      p.value ? (w(), D("div", Oe, [
        v(n(Y), {
          label: n(o)("显示所有可用属性"),
          checked: C.value,
          onChange: A
        }, null, 8, ["label", "checked"])
      ])) : P("", !0),
      (w(!0), D(H, null, re(s.group.items, (i) => (w(), D("div", null, [
        i.type === n(z).bindingValue ? (w(), T(Le, {
          key: 0,
          label: i.label,
          value: s.optionValues[i.name],
          id: s.optionValues.id,
          opt: { ...i.opt, lastBindingManager: n(U) },
          onChangeValue: (u) => {
            s.updateValue(i.name, u);
          },
          checked: m.get(i.name),
          onChangeCheck: (u) => r(i)
        }, null, 8, ["label", "value", "id", "opt", "onChangeValue", "checked", "onChangeCheck"])) : P("", !0),
        i.type === n(z).bindingNavigation && i.opt?.isNavButton ? (w(), T(ve, {
          key: 1,
          label: i.label,
          value: s.optionValues[i.name],
          opt: i.opt,
          onChangeValue: (u) => {
            s.updateValue(i.name, u);
          }
        }, null, 8, ["label", "value", "opt", "onChangeValue"])) : P("", !0),
        i.type === n(z).bindingExpression ? (w(), T(Be, {
          key: 2,
          label: i.label,
          value: s.optionValues[i.name],
          onChangeValue: (u) => {
            s.updateValue(i.name, u);
          }
        }, null, 8, ["label", "value", "onChangeValue"])) : P("", !0)
      ]))), 256)),
      v(n(O), { show: x.value }, {
        default: V(() => [
          t("div", Re, [
            v(n(K), {
              title: n(o)("绑定说明"),
              closeBtn: !0,
              onClose: e[2] || (e[2] = (i) => x.value = !1)
            }, {
              footer: V(() => [
                t("div", Ke, [
                  t("button", {
                    class: "btn-main",
                    onClick: e[1] || (e[1] = (i) => x.value = !1)
                  }, c(n(o)("关闭")), 1)
                ])
              ]),
              default: V(() => [
                t("div", ze, [
                  t("p", qe, c(n(o)("数据绑定优先级")), 1),
                  t("p", null, [
                    F(c(n(o)("导航目标绑定")) + " ", 1),
                    v(n(E), {
                      name: "arrowDown",
                      style: { transform: "rotate(-90deg)", "text-indent": "0" },
                      size: 16
                    }),
                    F(" " + c(n(o)("点位绑定")) + "。 ", 1)
                  ])
                ]),
                t("div", Ue, [
                  t("p", Fe, c(n(o)("默认状态匹配规则")), 1),
                  t("p", null, c(n(o)("1. 未配置默认状态时，图形的第一个状态为默认状态。")), 1),
                  t("p", null, c(n(o)("2. 当没有绑定点位或点位没有值时，图形显示默认状态。")), 1),
                  t("p", null, c(n(o)("3. 当绑定点位为开关量时，点位值为0，显示图形的第一个状态；点位值为1，显示图形的第二个状态。")), 1),
                  t("p", null, c(n(o)("4. 当绑定点位为状态量时，点位值为1，显示图形的第一个状态；点位值为2，显示图形的第二个状态，以此类推。")), 1),
                  t("p", null, c(n(o)("5. 当绑定点位为模拟量时，设图形状态总数为N，当点位值为0，显示图形的第一个状态；100除以该图形剩余的状态数，得到N-1个区间；当点位值处于第K个区间时，显示图形的第K+1个状态。")), 1)
                ])
              ]),
              _: 1
            }, 8, ["title"])
          ])
        ]),
        _: 1
      }, 8, ["show"])
    ]));
  }
});
export {
  Qe as default
};
