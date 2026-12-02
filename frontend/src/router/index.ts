import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import MilestoneTransferView from '@/views/MilestoneTransferView.vue'
import LogRecheckView from '@/views/LogRecheckView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 节点结转与日志补核有自己的状态机与动作表单，不走通用工作台。
    {
      path: '/milestone_transfer',
      name: 'milestone_transfer',
      component: MilestoneTransferView,
    },
    {
      path: '/log_recheck',
      name: 'log_recheck',
      component: LogRecheckView,
    },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
