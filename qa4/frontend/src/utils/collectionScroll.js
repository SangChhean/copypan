/**
 * 汇集阅读弹层：目录定位滚动（纯函数）。
 * 在滚动容器内把目标顶到粘性顶栏下方。
 */

/**
 * @param {number} scrollerRectTop getBoundingClientRect().top of scroll container
 * @param {number} targetRectTop getBoundingClientRect().top of heading
 * @param {number} scrollTop current scrollTop of container
 * @param {number} stickyHeight sticky header height (reader-bar)
 * @returns {number} scrollTop to apply
 */
export function collectionHeadingScrollTop(
  scrollerRectTop,
  targetRectTop,
  scrollTop,
  stickyHeight = 0,
) {
  const st = Number(scrollTop) || 0
  const sticky = Math.max(0, Number(stickyHeight) || 0)
  const next =
    (Number(targetRectTop) || 0) -
    (Number(scrollerRectTop) || 0) +
    st -
    sticky
  return Math.max(0, next)
}
