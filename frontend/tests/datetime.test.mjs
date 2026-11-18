import test from 'node:test'
import assert from 'node:assert/strict'

import {
  formatDate,
  formatDateTime,
  parseBackendDate,
  todayLocalDate,
} from '../src/utils/datetime.js'

test('naive UTC datetime is treated as UTC and shown in Beijing time', () => {
  assert.equal(formatDateTime('2026-11-18T09:30:00'), '2026/11/18 17:30')
})

test('explicit UTC and +08:00 offsets are respected', () => {
  assert.equal(formatDateTime('2026-11-18T09:30:00Z'), '2026/11/18 17:30')
  assert.equal(formatDateTime('2026-11-18T17:30:00+08:00'), '2026/11/18 17:30')
})

test('date-only strings are not shifted', () => {
  assert.equal(formatDate('2026-11-18'), '2026-11-18')
})

test('datetime crossing midnight uses the Beijing date', () => {
  assert.equal(formatDate('2026-11-18T16:30:00'), '2026/11/19')
})

test('empty or invalid values render as a dash', () => {
  assert.equal(formatDateTime(null), '-')
  assert.equal(formatDateTime(''), '-')
  assert.equal(formatDateTime('not-a-date'), '-')
  assert.equal(formatDate(null), '-')
})

test('parseBackendDate treats a naive datetime as UTC', () => {
  const date = parseBackendDate('2026-11-18T09:30:00')
  assert.equal(date.toISOString(), '2026-11-18T09:30:00.000Z')
})

test('todayLocalDate returns the Beijing calendar date', () => {
  assert.equal(
    todayLocalDate(new Date('2026-11-18T16:30:00Z')),
    '2026-11-19'
  )
})
