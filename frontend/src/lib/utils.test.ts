import { formatCapacity, formatDuration, formatPercent } from './utils'

describe('formatCapacity', () => {
  const TB = 1024 ** 4
  const GB = 1024 ** 3

  it('uses TB for drive-sized values', () => {
    // Backup drives are sold in TB, and "4096 GB" is not how anyone reads a
    // 4 TB disk.
    expect(formatCapacity(4 * TB)).toBe('4 TB')
    expect(formatCapacity(1.8 * TB)).toBe('1.8 TB')
  })

  it('hands anything below a terabyte to formatBytes unchanged', () => {
    expect(formatCapacity(500 * GB)).toBe('500 GB')
    expect(formatCapacity(12 * GB)).toBe('12 GB')
    expect(formatCapacity(1024)).toBe('1 KB')
  })

  it('renders an em-dash for a value that could not be measured', () => {
    expect(formatCapacity(null)).toBe('—')
    expect(formatCapacity(undefined)).toBe('—')
  })

  it('renders a genuinely empty drive as zero, not unknown', () => {
    expect(formatCapacity(0)).toBe('0 B')
  })
})

describe('formatPercent', () => {
  it('renders one decimal place', () => {
    expect(formatPercent(82.44)).toBe('82.4%')
  })

  it('keeps a trailing zero so a column of percentages stays aligned', () => {
    expect(formatPercent(60)).toBe('60.0%')
  })

  it('renders zero as a percentage, not as unknown', () => {
    // A drive that really is empty is a fact worth showing; only an unmeasured
    // one is unknown.
    expect(formatPercent(0)).toBe('0.0%')
  })

  it('renders an em-dash for a value that could not be measured', () => {
    expect(formatPercent(null)).toBe('—')
    expect(formatPercent(undefined)).toBe('—')
  })
})

describe('formatDuration', () => {
  it.each([
    [0, '0 sec'],
    [45, '45 sec'],
    [60, '1 min'],
    [89, '1 min 29 sec'],
    [3600, '1 hr'],
    [5400, '1 hr 30 min'],
    [18342, '5 hr 5 min'],
    [3599.9, '59 min 59 sec'],
  ])('%s seconds reads as %s', (seconds, expected) => {
    // Rounded down, two units: a 1 h 30 m run used to read "2 hr", 89 s "1 min",
    // and two tables printed raw seconds ("18342s").
    expect(formatDuration(seconds)).toBe(expected)
  })
})
