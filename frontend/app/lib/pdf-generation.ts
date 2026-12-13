import type { GenerationStatusSchema } from '~/api/types.gen'

export const generationStatusLabel: Record<
  GenerationStatusSchema['status'],
  string
> = {
  not_requested: '未作成',
  queued: '待機中',
  running: '処理中',
  succeeded: '完了',
  failed: '失敗',
}

export function isGenerationActive(generation: GenerationStatusSchema) {
  return generation.status === 'queued' || generation.status === 'running'
}
