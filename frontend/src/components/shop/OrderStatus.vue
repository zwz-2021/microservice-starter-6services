<script setup lang="ts">
import { computed } from 'vue'
import { orderLabels } from './format'
const props = defineProps<{ status: string }>()
const type = computed(() => props.status === 'PAID' ? 'success' : ['PAYMENT_FAILED', 'CREATE_FAILED'].includes(props.status) ? 'danger' : ['CANCELLED', 'EXPIRED'].includes(props.status) ? 'info' : 'warning')
</script>
<template><el-tag :type="type" effect="light" round>{{ orderLabels[status] || '状态待确认' }}</el-tag></template>
