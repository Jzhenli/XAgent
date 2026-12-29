import { shapePropertyGroupDef } from '../../rightPanelTools/PropertyTools/PropertyMetaTypes';
import { default as BasicButton } from './BasicButton';
import { default as BoundrayBoxRotate } from '../../common/BoundrayBoxRotate';
import { GBound, GTransform } from '../../DrawingArea';

/** 导航按钮的跳转配置结构（与右侧 BindingNavButtonRender 面板保持一致） */
export type NavButtonBindingValue = {
    jumpMode: 'url' | 'project';
    targetUrl: string;
    targetProjectId: string;
    targetProjectName: string;
    targetProjectType: string;
};
export default class NavButton extends BasicButton {
    /**
     * 使用 BoundrayBoxRotate 替代 BasicText 的 controlLines 体系，
     * 从而支持拖拽边缘控制点/边来改变按钮尺寸（与 BasicRectangle 行为一致）。
     */
    boundrayBoxRotate: BoundrayBoxRotate;
    constructor(opt: any);
    postConstruct(): void;
    displayName: string;
    options: any;
    propertyMeta: shapePropertyGroupDef[];
    getDefaultImg(): string;
    contains(x: number, y: number): boolean;
    withinBound(bound: GBound): boolean;
    getRectangle(angle: number): GBound;
    getControlPoints(): import('../../mouseHandler/GCtrlPoint').default[];
    getControlLines(): import('../../mouseHandler/GCtrlLine').default[];
    getControlRotations(): import('../../mouseHandler/GCtrlRotation').default[];
    updateTransform(): void;
    updateControls(): void;
    set(key: string, value: any): void;
    drift(dx: number, dy: number): void;
    implementTransform(transform: GTransform, scale: number, r: number): void;
    /**
     * 重写 BasicText 的绘制逻辑：
     * 背景按 options.width/height 绘制，文字在按钮内居中显示。
     * 注意：不能用 this.transMatrix（它含 scale(width,height)），
     * 否则 BackgroundRender(width,height) 会被二次放大 width*height 倍。
     * 这里像 BasicRectangle 一样只做 rotate+translate 变换。
     */
    draw(context: CanvasRenderingContext2D, zoom?: number): void;
    /** 运行态渲染（与 draw 逻辑一致，使用用户设定的尺寸） */
    drawRender(context: CanvasRenderingContext2D, zoom?: number): void;
    avoidMergePropOnInit(): boolean;
    hasCustomBinding(): boolean;
}
