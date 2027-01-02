"""画面幅と操作領域の共通判定。調べる部品と表示状態は点検ごとに選ぶ。"""

DIMENSIONS = """
  const overflow = Math.max(0, document.documentElement.scrollWidth - innerWidth);
  const tooSmall = (box, labeled = false) => box.height < 44 || (!labeled && box.width < 44);
"""
