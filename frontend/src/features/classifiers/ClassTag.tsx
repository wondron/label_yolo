import { classColor, className } from '../../entities/classes'
import { useProject } from '../workspace/useProject'

/** 一个类别：颜色块和名字。 */
export function ClassTag({ id }: { id: number }) {
  const { classes } = useProject()
  return <span className="class-name"><i className={`swatch ${id < classes.length ? '' : 'is-none'}`} style={id < classes.length ? { background: classColor(id) } : undefined} />{className(classes, id)}</span>
}
