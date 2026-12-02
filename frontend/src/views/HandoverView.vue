<template>
  <section class="page handover-page" data-module="dress_handover" data-testid="handover-page">
    <header class="page-head">
      <div>
        <h2>随车交接</h2>
        <p class="page-desc">
          礼服出库封箱件交给婚车司机运输并核对签收的统一凭证台：礼服试穿页与婚车调度页共享同一份交接状态，
          刷新页面后返回的箱号与司机和实际载运一致。
        </p>
      </div>
    </header>
    <HandoverConsole />
  </section>
</template>

<script setup lang="ts">
import HandoverConsole from '@/components/HandoverConsole.vue'
</script>
