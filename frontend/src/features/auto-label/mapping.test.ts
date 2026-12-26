import { expect, it } from 'vitest'
import { matchClasses } from './mapping'

it('没选过的按同名对上，大小写不管', () => {
  expect(matchClasses(['Person', 'head', 'dog'], ['head', 'person'], {})).toEqual({ Person: 1, head: 0, dog: null })
})

it('选过的照选的，选了「不要」就是不要；没选过的不受影响', () => {
  expect(matchClasses(['person', 'head', 'hat'], ['human', 'head', 'hat'], { person: 0, head: null })).toEqual({ person: 0, head: null, hat: 2 })
})

it('选过的类别删掉了，就不要', () => {
  expect(matchClasses(['person'], ['human'], { person: 5 })).toEqual({ person: null })
})

it('项目后来加了类别：选好的不动，同名的自己对上', () => {
  const chosen = { person: 0 }
  expect(matchClasses(['person', 'hat'], ['human'], chosen)).toEqual({ person: 0, hat: null })
  expect(matchClasses(['person', 'hat'], ['human', 'hat', 'person'], chosen)).toEqual({ person: 0, hat: 1 })
})
