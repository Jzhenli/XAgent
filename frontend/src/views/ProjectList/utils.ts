/**
 * 项目排序工具函数
 * 将排序序号编码到 name 字段中，格式：`001|实际项目名`
 * 不修改后端代码的前提下实现拖拽排序持久化
 */

/** 排序前缀的正则：匹配以"数字|"开头 */
const SORT_PREFIX_REGEX = /^(\d+)\|(.+)$/;

/**
 * 编码：给项目实际名称加上排序前缀
 * @param actualName 项目的实际显示名称（不含排序前缀）
 * @param sortOrder 排序序号（从 1 开始）
 * @returns 带排序前缀的完整 name 字符串
 */
export function encodeName(actualName: string, sortOrder: number): string {
  // 根据序号位数动态决定填充宽度：001-999 用 3 位，1000+ 自动扩展
  const width = sortOrder > 999 ? Math.max(3, String(sortOrder).length) : 3;
  const prefix = String(sortOrder).padStart(width, '0');
  return `${prefix}|${actualName}`;
}

/**
 * 解码：从项目 name 中提取实际显示名称（去掉排序前缀）
 * 如果没有排序前缀，原样返回
 */
export function decodeName(rawName: string): string {
  const match = rawName.match(SORT_PREFIX_REGEX);
  return match ? match[2] : rawName;
}

/**
 * 从项目 name 中提取排序值，用于排序比较
 * 无排序前缀的旧数据返回 Infinity（排到末尾）
 */
export function extractSortOrder(rawName: string): number {
  const match = rawName.match(SORT_PREFIX_REGEX);
  return match ? parseInt(match[1], 10) : Infinity;
}

/**
 * 检测项目 name 是否带有排序前缀
 */
export function hasSortPrefix(rawName: string): boolean {
  return SORT_PREFIX_REGEX.test(rawName);
}

/**
 * 从数组中获取当前最大排序序号
 * 无任何带排序前缀的项目时返回 0
 */
export function getMaxSortOrder(names: string[]): number {
  let max = 0;
  for (const name of names) {
    const order = extractSortOrder(name);
    if (order !== Infinity && order > max) {
      max = order;
    }
  }
  return max;
}
