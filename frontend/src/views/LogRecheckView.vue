<template>
  <section class="page" data-module="log_recheck">
    <header class="page-head">
      <div>
        <h2>日志补核</h2>
        <p class="page-desc">
          作业日志凭节点偏差确认依据办理补核。监理调证只核本节点自己签认过的原巡查记录（D90 不能代用）；
          开板复验须如实记录复验日期，不能补写成缺段当日已巡查，复验后办理重封。同一缺段只派一次补核。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          提出补核申请
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">补核申请总数</span>
        <strong class="stat-value">{{ rows.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待补核</span>
        <strong class="stat-value">{{ countByState('待补核') + countByState('待受理') }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">补核完成</span>
        <strong class="stat-value">{{ countByState('补核完成') }}</strong>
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
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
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
            暂无补核申请，先在节点结转页确认封板并取得偏差依据号
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>提出补核申请</h3>
        <label v-for="field in createFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="true" />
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
          补核 {{ activeRow?.['补核编号'] }} · 依据 {{ activeRow?.['偏差依据号'] }} ·
          缺段 {{ activeRow?.['缺段日期'] }} · 当前 {{ activeRow?.['状态说明'] }}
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
      <span>共 {{ rows.length }} 条补核申请</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { createEntry, listEntries, runAction as applyAction } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const MODULE_KEY = 'log_recheck'
const columns = [
  '补核编号', '节点编号', '结转编号', '偏差依据号', '缺段日期', '申请说明',
  '补核方式', '复验日期', '重封日期', '调证记录编号', '监理签认', '状态说明',
]
const createFields = ['节点编号', '结转编号', '缺段日期', '申请说明', '负责人', '附注']

const ACTION_FIELDS: Record<string, string[]> = {
  提交申请: [],
  开板复验: ['复验日期'],
  复验签认: ['监理签认'],
  办理重封: ['重封日期'],
  监理调证: ['调证记录编号'],
  调证签认: ['监理签认'],
  撤回记录: [],
}

const rows = ref<EntryRow[]>([])
const errorMessage = ref('')
const showCreate = ref(false)
const createValues = ref<Record<string, string>>({})
const activeAction = ref('')
const activeRow = ref<EntryRow | null>(null)
const actionValues = ref<Record<string, string>>({})

const stateSummary = computed(() =>
  ['待受理', '待补核', '补核完成', '已撤回']
    .map((state) => ({ state, count: countByState(state) }))
    .filter((item) => item.count > 0),
)

function countByState(state: string): number {
  return rows.value.filter((row) => row['状态说明'] === state).length
}

function availableActions(row: EntryRow): string[] {
  return String(row['可执行动作'] || '').split('、').map((item) => item.trim()).filter(Boolean)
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
    errorMessage.value = error instanceof Error ? error.message : '日志补核读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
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
