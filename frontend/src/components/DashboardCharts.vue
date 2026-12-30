<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use } from 'echarts/core'
import { PieChart } from 'echarts/charts'
import { TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { formatNumber } from '../lib/domain.js'
import { options, stages } from '../lib/product.js'

use([PieChart, TooltipComponent, CanvasRenderer])

const props = defineProps({
  summary: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})
const emit = defineEmits(['navigate-stage', 'navigate-type', 'navigate-grade'])

const distributionElement = ref(null)
const distributionMode = ref('type')
const stageColors = ['--chart-lilac', '--chart-mauve', '--chart-violet', '--primary', '--warning', '--danger']
const supplyColors = ['#6D28D9', '#2563EB', '#0D9488', '#D97706', '#DC2626', '#475569']
const gradeColors = ['#6D28D9', '#2563EB', '#0D9488', '#D97706']
const distributionRows = computed(() => {
  const byType = distributionMode.value === 'type'
  const values = (byType ? props.summary?.by_type : props.summary?.by_grade) || {}
  const colors = byType ? supplyColors : gradeColors
  return options(byType ? 'category' : 'grade', true).map(({ value: code, label }, index) => ({
    code, label, value: Number(values[code]) || 0, color: colors[index % colors.length],
  })).filter(row => row.value > 0)
})
const stageRows = computed(() => stages.value.map((stage, index) => ({
  ...stage, count: Number(props.summary?.by_stage?.[stage.code]) || 0,
  color: stage.is_frozen ? '--danger' : stage.is_risk ? '--warning' : stageColors[index % 4],
})))
const maxStageCount = computed(() => Math.max(1, ...stageRows.value.map(stage => stage.count)))
const total = computed(() => Number(props.summary?.total) || 0)
const hasData = computed(() => total.value > 0)
let distributionChart
let observer
let destroyed = false

function draw() {
  if (destroyed || !distributionChart) return
  const style = getComputedStyle(distributionElement.value)
  const token = name => style.getPropertyValue(name).trim()
  const fontFamily = token('--font-sans')
  const textColor = token('--text-secondary')
  const surface = token('--surface')

  distributionChart.setOption({
    animationDuration: 380,
    color: distributionRows.value.map(row => row.color),
    textStyle: { fontFamily, fontSize: 12, color: textColor },
    tooltip: { trigger: 'item', renderMode: 'richText', confine: true, formatter: '{b}：{c} 家（{d}%）', textStyle: { fontSize: 12 } },
    series: [{
      type: 'pie', radius: ['53%', '75%'], center: ['50%', '50%'],
      avoidLabelOverlap: true, label: { show: false }, labelLine: { show: false },
      itemStyle: { borderColor: surface, borderWidth: 2 },
      emphasis: { scaleSize: 5, label: { show: false } },
      data: distributionRows.value.map(({ code, label, value }) => ({ id: code, name: label, value })),
    }],
  }, { notMerge: true })
  resize()
}

function selectDistribution(name) {
  if (!props.loading && distributionRows.value.some(row => row.code === name)) {
    emit(distributionMode.value === 'type' ? 'navigate-type' : 'navigate-grade', name)
  }
}

function resize() {
  distributionChart?.resize()
}

onMounted(() => {
  distributionChart = init(distributionElement.value)
  distributionChart.on('click', params => selectDistribution(params.data.id))
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(resize)
    observer.observe(distributionElement.value)
  }
  window.addEventListener('resize', resize)
  draw()
})

watch(() => [props.summary, distributionMode.value], async () => {
  await nextTick()
  draw()
}, { deep: true })

onBeforeUnmount(() => {
  destroyed = true
  observer?.disconnect()
  window.removeEventListener('resize', resize)
  distributionChart?.dispose()
})
</script>

<template>
  <section class="dashboard-charts" aria-label="供应链看板" :aria-busy="loading">
    <article class="panel chart-card">
      <header class="panel-header chart-heading">
        <div><h2 class="panel-title">准入进展</h2></div>
        <span class="chart-context">{{ total }} 家</span>
      </header>
      <div class="chart-body stage-chart-body">
        <ul v-if="hasData && !loading" class="stage-bars" aria-label="供应商按合作阶段分布">
          <li v-for="stage in stageRows" :key="stage.code">
            <button type="button" class="stage-row" :disabled="!stage.count" :aria-label="`${stage.name} ${stage.count} 家`" @click="emit('navigate-stage', stage.code)">
              <span class="stage-name">{{ stage.name }}</span>
              <span class="stage-measure">
                <span class="stage-bar" :style="{ width: `${stage.count / maxStageCount * 100}%`, backgroundColor: `var(${stage.color})` }"></span>
                <span class="stage-count">{{ stage.count }}</span>
              </span>
            </button>
          </li>
        </ul>
        <div v-if="loading" class="chart-overlay" role="status">加载中…</div>
        <div v-else-if="!hasData" class="chart-overlay">暂无数据</div>
      </div>
    </article>
    <article class="panel chart-card">
      <header class="panel-header chart-heading">
        <div><h2 class="panel-title">供应结构</h2></div>
        <div class="chart-switch" aria-label="供应结构维度">
          <button type="button" :class="{ active: distributionMode === 'type' }" :aria-pressed="distributionMode === 'type'" @click="distributionMode = 'type'">类别</button>
          <button type="button" :class="{ active: distributionMode === 'grade' }" :aria-pressed="distributionMode === 'grade'" @click="distributionMode = 'grade'">等级</button>
        </div>
      </header>
      <div class="chart-body distribution-body">
        <div class="distribution-ring" :class="{ 'chart-dimmed': !hasData || loading }">
          <div ref="distributionElement" class="chart-canvas" role="img" :aria-label="`供应商按${distributionMode === 'type' ? '类别' : '等级'}分布环形图`"></div>
          <div v-if="hasData && !loading" class="chart-total" aria-hidden="true"><strong>{{ formatNumber(total) }}</strong><span>供应商</span></div>
        </div>
        <ul v-if="hasData && !loading" class="distribution-legend" aria-label="供应结构图例">
          <li v-for="row in distributionRows" :key="row.code">
            <button type="button" @click="selectDistribution(row.code)">
              <i :style="{ backgroundColor: row.color }" aria-hidden="true"></i>
              <span>{{ row.label }}</span><span class="legend-number">{{ formatNumber(row.value) }}</span>
            </button>
          </li>
        </ul>
        <div v-if="loading" class="chart-overlay" role="status">加载中…</div>
        <div v-else-if="!hasData" class="chart-overlay">暂无数据</div>
      </div>
    </article>
  </section>
</template>

<style scoped>
.dashboard-charts { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.chart-card { min-width: 0; overflow: hidden; border-radius: 8px; }
.chart-heading { padding: 10px 14px; min-height: 42px; }
.chart-context { font-size: 12px; color: var(--text-secondary); font-variant-numeric: tabular-nums; }
.chart-body { position: relative; padding: 0 10px 8px; }
.distribution-body { display: grid; grid-template-columns: minmax(0, 1fr) minmax(112px, .8fr); gap: 8px; align-items: center; }
.distribution-ring { position: relative; min-width: 0; }
.chart-canvas { width: 100%; height: 172px; }
.chart-total { position: absolute; inset: 0; display: grid; place-content: center; text-align: center; gap: 2px; pointer-events: none; }
.chart-total strong { font-size: 22px; font-weight: 600; color: var(--text-primary); }
.chart-total span { color: var(--text-secondary); font-size: 12px; }
.distribution-legend { display: grid; gap: 2px; margin: 0 6px 0 0; padding: 0; list-style: none; }
.distribution-legend button { width: 100%; display: grid; grid-template-columns: 9px minmax(0, 1fr) auto; gap: 8px; align-items: center; border: 0; border-radius: 6px; background: transparent; color: var(--text-secondary); padding: 4px 6px; text-align: left; font-size: 12px; }
.distribution-legend button:hover { background: var(--row-hover); color: var(--text-primary); }
.distribution-legend button:focus-visible { outline-offset: -2px; }
.distribution-legend i { height: 9px; border-radius: 50%; }
.legend-number { white-space: nowrap; text-align: right; color: var(--text); }
.stage-chart-body { min-height: 180px; padding-inline: 14px; }
.stage-bars { display: grid; gap: 3px; margin: 0; padding: 2px 0; list-style: none; }
.stage-row { display: grid; grid-template-columns: minmax(4em, 28%) minmax(0, 1fr); align-items: center; gap: 12px; width: 100%; min-height: 21px; padding: 0; border: 0; border-radius: 4px; background: transparent; color: var(--text-secondary); text-align: left; font-size: 12px; }
.stage-row:hover:not(:disabled) { background: var(--row-hover); }
.stage-row:disabled { opacity: 1; cursor: default; }
.stage-name { overflow-wrap: anywhere; }
.stage-measure { display: flex; align-items: center; gap: 7px; padding-right: 6ch; }
.stage-bar { height: 10px; flex-shrink: 0; border-radius: 3px; }
.stage-count { color: var(--text); font-variant-numeric: tabular-nums; }
.chart-dimmed { opacity: 0.15; }
.chart-overlay { position: absolute; inset: 0; display: grid; place-items: center; color: var(--text-secondary); font-size: 13px; pointer-events: none; }
.chart-switch { display: inline-flex; border: 1px solid var(--control-border); background: var(--surface-secondary); border-radius: var(--control-radius); padding: 2px; }
.chart-switch button { border: 0; background: transparent; padding: 4px 10px; border-radius: 6px; color: var(--text-secondary); font: inherit; font-size: 12px; cursor: pointer; line-height: 1.35; }
.chart-switch button.active { background: var(--selected); color: var(--primary); font-weight: 600; }
.chart-switch button:focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }
@media (max-width: 900px) { .dashboard-charts { grid-template-columns: 1fr; } }
</style>
