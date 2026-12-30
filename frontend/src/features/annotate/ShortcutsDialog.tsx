import { Dialog } from '../../shared/dialog'

const GROUPS: readonly { title: string; keys: readonly (readonly [string, string])[] }[] = [
  { title: '画框', keys: [
    ['拖动', '画一个框；在选中的框里拖是挪动，拖边角是改大小'],
    ['Shift + 拖动', '在选中的框里面再画一个'],
    ['1 – 9', '选类别；选中了框时，改这个框的类别'],
    ['E', '类别多于 9 个时，按名字找类别'],
    ['Delete', '删除选中的框'],
    ['Ctrl + Z', '撤销；Ctrl + Y 重做'],
    ['C', '把上一张的框复制过来'],
  ] },
  { title: '换图、定结果', keys: [
    ['W  →', '下一张'],
    ['Q  ←', '上一张'],
    ['S', '模型标的都对：确认，去下一张'],
    ['N', '图里没有目标（负样本），去下一张'],
    ['X', '跳过，不进数据集，去下一张'],
    ['A', '让模型标这一张，替换现有的框；Ctrl + Z 能恢复'],
    ['Shift + Delete', '直接删除这张图片，不能恢复'],
  ] },
  { title: '一次处理多张', keys: [
    ['点「选择」', '图片列表上面的按钮；勾几张，一起挪到另一批或者删掉'],
    ['Shift + 点', '从上一次点的那张到这一张，中间的一起勾上；这一张本来勾着的话，一起去掉'],
  ] },
  { title: '看清楚', keys: [
    ['停在框上', '显示它是哪个类别；选中的框一直显示'],
    ['滚轮', '缩放；右下角能直接填倍率'],
    ['空格 + 拖动', '挪动画面，按住中键拖也行'],
    ['F', '整张图放进画布'],
    ['按住 H', '暂时藏起所有的框'],
    ['/', '按图片名找'],
  ] },
  { title: '标注质检，点开图放大看时', keys: [
    ['A', '没处理的都按模型的改，看下一张'],
    ['S', '标注没错，都不改，看下一张'],
    ['←  →', '上一张、下一张，到了这一页的头尾接着翻页'],
    ['E', '去标注页改这一张，改完点「回到标注质检」'],
    ['Esc', '关掉'],
  ] },
]

export function ShortcutsDialog({ onClose }: { onClose: () => void }) {
  return <Dialog title="快捷键" onClose={onClose} wide>
    {/* 焦点放在内容上：一打开就能用上下键往下看 */}
    <div className="shortcuts" tabIndex={-1} data-autofocus>{GROUPS.map(({ title, keys }) => <section key={title}>
      <h2>{title}</h2>
      <dl>{keys.map(([key, what]) => <div key={key}><dt><kbd>{key}</kbd></dt><dd>{what}</dd></div>)}</dl>
    </section>)}</div>
  </Dialog>
}
