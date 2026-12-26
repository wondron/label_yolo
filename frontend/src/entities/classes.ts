/** 在照片上够显眼，相邻的几个又分得开。前 12 个沿用原来标注工具的顺序。 */
const PALETTE = [
  '#ff3b30', '#0a84ff', '#34c759', '#ff9f0a', '#bf5af2', '#00c7be',
  '#ffd60a', '#ff2d92', '#5e5ce6', '#a2845e', '#64d2ff', '#9be000',
  '#ff4fd8', '#ff6d00', '#12a178', '#afb42b', '#ff375f', '#1de9b6',
  '#ff8a65', '#00a0d2',
] as const

/** 编号不会变，所以一个类别的颜色也不会变。 */
export function classColor(id: number): string {
  return PALETTE[id % PALETTE.length]
}

/** 写在 classColor(id) 上面的字，黑的白的哪个清楚用哪个。 */
export function classTextColor(id: number): string {
  const value = Number.parseInt(classColor(id).slice(1), 16)
  const brightness = 0.299 * (value >> 16) + 0.587 * ((value >> 8) & 255) + 0.114 * (value & 255)
  return brightness > 150 ? '#000' : '#fff'
}

export function className(classes: readonly string[], id: number): string {
  return classes[id] ?? `类别 ${id}（没有定义）`
}

/** 一行一个；空行和重复的不要。标签文件（classes.txt、human.txt 这种）就是这个样子。 */
export function parseClassLines(text: string): string[] {
  const seen = new Set<string>()
  return text.replace(/^\uFEFF/, '').split(/\r?\n/).map(line => line.trim().replace(/\s+/g, ' ')).filter(name => {
    const key = name.toLowerCase()
    if (!name || seen.has(key)) return false
    seen.add(key)
    return true
  })
}
