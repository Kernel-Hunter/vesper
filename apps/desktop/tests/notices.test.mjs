// Which system notifications the app shows and takes back. Run after `npm run build`.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import notices from '../dist/notices.js'

const { Notices, readEvents } = notices

function setup(looksAt = null) {
  const log = []
  const desk = { looksAt } // the chat in the window the user is in; undefined: a window without a chat; null: another app
  const n = new Notices({
    show: x => log.push(`show ${x.key} | ${x.title} | ${x.body}`),
    close: key => log.push(`close ${key}`),
    badge: count => log.push(`badge ${count}`),
    inUse: () => desk.looksAt !== null,
    looksAt: session => desk.looksAt === session,
  })
  return { n, log, desk, take: () => log.splice(0) }
}
const chat = (session, ids, text = 'Needs your OK to run npm test') => ({ ids, session, title: `Chat ${session}`, text })

test('a chat that waits shows one notification, and loses it when it is answered', () => {
  const { n, take } = setup()
  n.waiting([])
  assert.deepEqual(take(), [])
  n.waiting([chat('a1', ['1'])])
  assert.deepEqual(take(), ['badge 1', 'show waiting:a1 | Chat a1 | Needs your OK to run npm test'])
  n.waiting([chat('a1', ['1'])]) // the same again, after a lost connection
  assert.deepEqual(take(), [])
  n.waiting([])
  assert.deepEqual(take(), ['close waiting:a1', 'badge 0'])
})

test('helpers that ask at the same time share one notification, a new question renews it', () => {
  const { n, take } = setup()
  n.waiting([chat('a1', ['1', '2'], 'first')])
  n.waiting([chat('a1', ['2'], 'second')]) // one of the two was answered
  assert.deepEqual(take(), ['badge 1', 'show waiting:a1 | Chat a1 | first'])
  n.waiting([chat('a1', ['3'], 'third')])
  assert.deepEqual(take(), ['show waiting:a1 | Chat a1 | third'])
})

test('nothing shows for the chat the user is looking at, also not when they leave it later', () => {
  const { n, desk, take } = setup('a1')
  n.waiting([chat('a1', ['1']), chat('b2', ['2'])])
  assert.deepEqual(take(), ['badge 2', 'show waiting:b2 | Chat b2 | Needs your OK to run npm test'])
  desk.looksAt = null
  n.waiting([chat('a1', ['1'])])
  assert.deepEqual(take(), ['close waiting:b2', 'badge 1'])
  n.finished({ n: 1, session: 'a1', title: 'Chat a1', ok: true, text: 'Written.' })
  assert.deepEqual(take(), ['show finished:a1 | Chat a1 | Done: Written.'])
})

test('opening a chat takes its notifications away', () => {
  const { n, take } = setup()
  n.waiting([chat('a1', ['1'])])
  n.finished({ n: 1, session: 'b2', title: 'Chat b2', ok: false, text: 'No credit left.' })
  take()
  n.looked('b2')
  n.looked('a1')
  n.looked('a1')
  assert.deepEqual(take(), ['close finished:b2', 'close waiting:a1'])
  n.waiting([])
  assert.deepEqual(take(), ['badge 0'])
})

test('an answer that ends: what it says, in every case', () => {
  const { n, desk, take } = setup()
  const end = x => { n.finished({ n: 1, session: 'a1', title: 'T', ok: true, text: '', ...x }); return take() }
  assert.deepEqual(end({}), ['show finished:a1 | T | Done.'])
  assert.deepEqual(end({ ok: false, text: 'No key.' }), ['show finished:a1 | T | Stopped with an error: No key.'])
  assert.deepEqual(end({ session: '', ok: false, text: 'x' }), ['show finished: | T | Stopped with an error: x'])
  desk.looksAt = undefined // Vesper is in front, on a chat that was never saved
  assert.deepEqual(end({ session: '', ok: false, text: 'x' }), [])
})

test('quitting clears everything', () => {
  const { n, take } = setup()
  n.waiting([chat('a1', ['1'])])
  n.finished({ n: 1, session: 'b2', title: 'T', ok: true, text: 'x' })
  take()
  n.clear()
  assert.deepEqual(take(), ['close waiting:a1', 'close finished:b2', 'badge 0'])
})

test('the stream is read in pieces of any size', async () => {
  const text = 'event: waiting\ndata: {"chats": [{"title": "Été 你"}]}\n\n: ping\n\nevent: finished\ndata: {"n": 1}\n\nevent: wai'
  const bytes = new TextEncoder().encode(text)
  for (const size of [1, 7, bytes.length]) {
    const body = new ReadableStream({
      start(c) { for (let i = 0; i < bytes.length; i += size) c.enqueue(bytes.slice(i, i + size)); c.close() },
    })
    const seen = []
    for await (const e of readEvents(body)) seen.push(e)
    assert.deepEqual(seen, [{ event: 'waiting', data: { chats: [{ title: 'Été 你' }] } }, { event: 'finished', data: { n: 1 } }])
  }
})
