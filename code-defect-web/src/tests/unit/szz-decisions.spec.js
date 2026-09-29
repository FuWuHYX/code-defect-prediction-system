import { describe, expect, it } from 'vitest'
import {
  SZZ_DECISION_CHUNK_SIZE,
  buildDecisions,
  chunkDecisions,
  createChunkMerge,
  ensureDecisionSlot,
  mergeChunkResult,
  seedDecisions
} from '@/utils/szz-decisions'

describe('szz-decisions 纯函数', () => {
  it('ensureDecisionSlot 仅在缺失时建槽位，不覆盖已有编辑', () => {
    const map = { 1: { decision: 'ACCEPT', note: '保留' } }
    ensureDecisionSlot(map, 1)
    ensureDecisionSlot(map, 2)
    expect(map[1]).toEqual({ decision: 'ACCEPT', note: '保留' })
    expect(map[2]).toEqual({ decision: '', note: '' })
  })

  it('seedDecisions 用服务端值填空，本地编辑优先', () => {
    const map = { 1: { decision: 'REJECT', note: '本地备注' } }
    seedDecisions(map, [
      { inducingCommitId: 1, decision: 'ACCEPT', note: '服务端备注' },
      { inducingCommitId: 2, decision: 'ACCEPT', note: '' },
      { inducingCommitId: 3 }
    ])
    expect(map[1]).toEqual({ decision: 'REJECT', note: '本地备注' })
    expect(map[2]).toEqual({ decision: 'ACCEPT', note: '' })
    expect(map[3]).toEqual({ decision: '', note: '' })
  })

  it('buildDecisions 本地决策覆盖服务端，备注本地优先，无任何决策才过滤', () => {
    const rows = [
      { inducingCommitId: 1, decision: 'ACCEPT', note: '旧备注' },
      { inducingCommitId: 2, decision: '', note: '' },
      { inducingCommitId: 3, decision: 'REJECT', note: '服务端备注3' },
      { inducingCommitId: 4, decision: 'ACCEPT', note: '' },
      { inducingCommitId: 5, decision: '', note: '' }
    ]
    const map = {
      // 本地只改备注：decision 空串回退服务端 ACCEPT，note 用 ?? 本地优先
      1: { decision: '', note: '新备注' },
      2: { decision: 'REJECT', note: '' }, // 本地新增驳回
      4: { decision: 'ACCEPT', note: '本地备注4' },
      5: { decision: '', note: '' } // 本地与服务端都没决策 → 过滤
    }
    const result = buildDecisions(rows, map)
    expect(result).toEqual([
      { commitId: 1, decision: 'ACCEPT', note: '新备注' },
      { commitId: 2, decision: 'REJECT', note: '' },
      { commitId: 3, decision: 'REJECT', note: '服务端备注3' },
      { commitId: 4, decision: 'ACCEPT', note: '本地备注4' }
    ])
  })

  it('buildDecisions 空表返回空数组', () => {
    expect(buildDecisions([], {})).toEqual([])
  })

  it('chunkDecisions 按 500 切片，边界精确', () => {
    expect(chunkDecisions([])).toEqual([])
    const one = Array.from({ length: 1 }, (_, i) => ({ commitId: i }))
    expect(chunkDecisions(one)).toHaveLength(1)
    const exact = Array.from({ length: SZZ_DECISION_CHUNK_SIZE }, (_, i) => ({ commitId: i }))
    expect(chunkDecisions(exact)).toHaveLength(1)
    const overflow = Array.from({ length: SZZ_DECISION_CHUNK_SIZE + 1 }, (_, i) => ({ commitId: i }))
    const chunks = chunkDecisions(overflow)
    expect(chunks).toHaveLength(2)
    expect(chunks[0]).toHaveLength(500)
    expect(chunks[1]).toHaveLength(1)
    expect(chunkDecisions([1, 2, 3, 4, 5], 2)).toEqual([[1, 2], [3, 4], [5]])
  })

  it('mergeChunkResult 累加计数 / 拼接数组 / 后到 labelStats 覆盖', () => {
    const merged = createChunkMerge('apply')
    mergeChunkResult(merged, {
      accepted: '3', rejected: 1, wouldWrite: 2, applied: 2,
      skipped: [{ commitId: 9, reason: 'ALREADY_SZZ' }],
      errors: [],
      labelStats: { total: 10, positive: 3 }
    })
    mergeChunkResult(merged, {
      accepted: 2, rejected: 'x', wouldWrite: 1, applied: 0,
      skipped: [{ commitId: 10, reason: 'LABEL_CONFLICT' }],
      errors: [{ commitId: 11, message: 'boom' }],
      labelStats: { total: 11, positive: 5 }
    })
    expect(merged).toMatchObject({
      mode: 'apply', accepted: 5, rejected: 1, wouldWrite: 3, applied: 2
    })
    expect(merged.skipped).toHaveLength(2)
    expect(merged.errors).toEqual([{ commitId: 11, message: 'boom' }])
    expect(merged.labelStats).toEqual({ total: 11, positive: 5 })
  })

  it('mergeChunkResult 对 null / 缺字段稳健', () => {
    const merged = createChunkMerge('review')
    mergeChunkResult(merged, {})
    expect(merged.skipped).toEqual([])
    expect(merged.errors).toEqual([])
    expect(merged.labelStats).toBeNull()
  })
})
