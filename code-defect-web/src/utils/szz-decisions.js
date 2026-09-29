/**
 * SZZ 人工审核决策的纯函数集合（无 Vue / 网络依赖）：
 * 行内槽位维护、跨页决策汇总、按引擎上限分片、分片结果合并。
 * 从 SzzLabelPanel 抽离，便于 Vitest 锁定提交口径。
 */

/** 引擎单次 /api/szz/apply 决策条数上限（服务端 @Size(max=500) 同源） */
export const SZZ_DECISION_CHUNK_SIZE = 500

/**
 * 打开备注弹层前保证行内槽位存在，避免 textarea 绑定到 undefined。
 * 直接原地修改 decisionMap（与组件 reactive 对象同源）。
 */
export function ensureDecisionSlot(decisionMap, inducingCommitId) {
  if (!decisionMap[inducingCommitId]) {
    decisionMap[inducingCommitId] = { decision: '', note: '' }
  }
  return decisionMap
}

/**
 * 用服务端已保存决策初始化本地编辑表；已有本地编辑（用户刚操作但未保存）优先保留。
 */
export function seedDecisions(decisionMap, rows) {
  rows.forEach((c) => {
    if (!decisionMap[c.inducingCommitId]) {
      decisionMap[c.inducingCommitId] = { decision: c.decision || '', note: c.note || '' }
    }
  })
  return decisionMap
}

/**
 * 全量候选 + 本地编辑 → 提交载荷：
 * - 本地决策优先于服务端旧值（未保存的编辑不能丢）；
 * - 备注同样本地优先，其次回退服务端备注；
 * - 仅保留 ACCEPT / REJECT，空决策不提交。
 */
export function buildDecisions(rows, decisionMap) {
  return rows
    .map((c) => {
      const local = decisionMap[c.inducingCommitId]
      return {
        commitId: c.inducingCommitId,
        decision: local?.decision || c.decision || '',
        note: local?.note ?? c.note ?? ''
      }
    })
    .filter((d) => d.decision === 'ACCEPT' || d.decision === 'REJECT')
}

/** 按引擎上限切片（默认 500），空数组返回 [] */
export function chunkDecisions(decisions, chunkSize = SZZ_DECISION_CHUNK_SIZE) {
  const chunks = []
  for (let i = 0; i < decisions.length; i += chunkSize) {
    chunks.push(decisions.slice(i, i + chunkSize))
  }
  return chunks
}

/** 分片提交结果累加器初始值 */
export function createChunkMerge(mode) {
  return {
    mode,
    accepted: 0,
    rejected: 0,
    wouldWrite: 0,
    applied: 0,
    skipped: [],
    errors: [],
    labelStats: null
  }
}

/**
 * 合并单个分片响应到累计结果：
 * 计数值强制 Number 后累加；skipped / errors 按顺序拼接；
 * labelStats 以后到达的分片为准（各分片口径一致）。
 */
export function mergeChunkResult(merged, data) {
  merged.accepted += Number(data.accepted) || 0
  merged.rejected += Number(data.rejected) || 0
  merged.wouldWrite += Number(data.wouldWrite) || 0
  merged.applied += Number(data.applied) || 0
  if (Array.isArray(data.skipped)) merged.skipped.push(...data.skipped)
  if (Array.isArray(data.errors)) merged.errors.push(...data.errors)
  if (data.labelStats) merged.labelStats = data.labelStats
  return merged
}
