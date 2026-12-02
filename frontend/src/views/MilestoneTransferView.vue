<template>
  <section class="page" data-module="milestone_transfer">
    <header class="page-head">
      <div>
        <h2>节点结转</h2>
        <p class="page-desc">
          班组凭完工日志申报实际完工日，项目经理确认后生成节点偏差确认依据；更正产生新版本，
          原版本按原结转编号留存。应核区间为实际完工次日至封板前，缺段未补足不得放行下一道工序。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记节点结转
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">结转总数</span>
        <strong class="stat-value">{{ rows.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待复核确认</span>
        <strong class="stat-value">{{ countByState('待复核确认') }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已放行下一道工序</span>
        <strong class="stat-value">{{ countByState('已放行') }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in stateSummary" :key="item.state" class="legend-item">
        {{ item.state }}：{{ item.count }}
      </span>
    </p>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in columns" :key="column">{{ column }}</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="String(row.id)"
          :data-testid="`row-${row.id}`"
          :data-status="String(row.status)"
          :class="{ 'row-superseded': row['状态说明'] === '已更正版本' }"
        >
          <td v-for="column in columns" :key="column">{{ row[column] || '—' }}</td>
          <td class="row-actions">
            <button
              v-for="action in availableActions(row)"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="openAction(action, row)"
            >
              {{ action }}
            </button>
            <span v-if="!availableActions(row).length" class="muted-text">无</span>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="columns.length + 1" class="empty-state">
            暂无节点结转，先由班组登记实际完工日申报
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记节点结转</h3>
        <label v-for="field in createFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="requiredCreate.includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit">确认登记</button>
        </div>
      </form>
    </div>

    <div v-if="activeAction" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitAction">
        <h3>{{ activeAction }}</h3>
        <p class="page-desc">
          结转 {{ activeRow?.['结转编号'] }} · {{ activeRow?.['偏差依据号'] }} ·
          当前 {{ activeRow?.['状态说明'] }}
        </p>
        <label v-for="field in actionFields(activeAction)" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="actionValues[field]" :data-testid="`action-field-${field}`" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="activeAction = ''">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit">提交</button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ rows.length }} 条结转记录（含已更正的历史版本）</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { createEntry, listEntries, runAction as applyAction } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const MODULE_KEY = 'milestone_transfer'
const columns = [
  '节点编号', '节点名称', '计划完工日', '申报完工日', '确认完工日', '偏差天数',
  '版本号', '结转编号', '偏差依据号', '状态说明', '封板日期', '应核区间',
  '缺段日期', '放行依据', '同步补核',
]
const createFields = ['节点编号', '节点名称', '计划完工日', '申报完工日', '负责人', '附注']
const requiredCreate = ['节点编号', '节点名称', '计划完工日', '申报完工日']

const ACTION_FIELDS: Record<string, string[]> = {
  确认偏差: ['确认完工日'],
  办理封板: ['封板日期'],
  更正结转: ['确认完工日', '更正原因'],
  同步补核: [],
  复核确认: [],
  放行下一道工序: [],
  撤回记录: [],
}

const rows = ref<EntryRow[]>([])
const errorMessage = ref('')
const showCreate = ref(false)
const createValues = ref<Record<string, string>>({})
const activeAction = ref('')
const activeRow = ref<EntryRow | null>(null)
const actionValues = ref<Record<string, string>>({})

const stateSummary = computed(() => {
  const states = ['待确认', '已确认', '已封板', '待复核确认', '复核完成', '已放行', '已更正版本', '已撤回']
  return states
    .map((state) => ({ state, count: rows.value.filter((row) => row['状态说明'] === state).length }))
    .filter((item) => item.count > 0)
})

function countByState(state: string): number {
  return rows.value.filter((row) => row['状态说明'] === state).length
}

function availableActions(row: EntryRow): string[] {
  const raw = String(row['可执行动作'] || '')
  return raw.split('、').map((item) => item.trim()).filter(Boolean)
}

function actionFields(action: string): string[] {
  return ACTION_FIELDS[action] ?? []
}

function openCreate() {
  createValues.value = Object.fromEntries(createFields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  errorMessage.value = ''
  const result = await createEntry(MODULE_KEY, createValues.value)
  if (!result.ok) {
    errorMessage.value = result.message
    return
  }
  showCreate.value = false
  await reload()
}

function openAction(action: string, row: EntryRow) {
  activeAction.value = action
  activeRow.value = row
  actionValues.value = Object.fromEntries(actionFields(action).map((field) => [field, '']))
  errorMessage.value = ''
}

async function submitAction() {
  if (!activeRow.value) return
  const result = await applyAction(MODULE_KEY, Number(activeRow.value.id), activeAction.value, actionValues.value)
  if (!result.ok) {
    errorMessage.value = result.message
    return
  }
  activeAction.value = ''
  await reload()
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(MODULE_KEY)
    rows.value = payload.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '节点结转读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.row-superseded {
  color: #50665e;
  background: #f4f7f3;
}
.muted-text {
  color: #50665e;
  font-size: 12px;
}
.legend-item {
  display: inline-block;
  margin-right: 14px;
  font-size: 12px;
  color: #50665e;
}
</style>
