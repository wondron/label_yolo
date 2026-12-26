import type { ClassMap } from '../../entities/types'

/** 模型的每个类别对到项目的哪个类别：选过的照选的，没选过的按同名对上。后端的 match_classes 是同一个规则。 */
export function matchClasses(modelClasses: readonly string[], classes: readonly string[], chosen: Readonly<ClassMap>): ClassMap {
  return Object.fromEntries(modelClasses.map(name => {
    const id = Object.hasOwn(chosen, name) ? chosen[name]
      : classes.findIndex(other => other.trim().toLowerCase() === name.trim().toLowerCase())
    return [name, id !== null && id >= 0 && id < classes.length ? id : null] // 选过的那个类别可能已经删了
  }))
}
