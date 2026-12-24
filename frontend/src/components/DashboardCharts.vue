<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use } from 'echarts/core'
import { PieChart } from 'echarts/charts'
import { GraphicComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { STAGES } from '../lib/domain.js'

use([PieChart, GraphicComponent, LegendComponent, TooltipComponent, CanvasRenderer])

const props = defineProps({
  summary: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})
const emit = defineEmits(['navigate-stage', 'navigate-type', 'navigate-grade'])

const distributionElement = ref(null)
const distributionMode = ref('type')
const lavender = ['--chart-lavender', '--chart-lilac', '--chart-mauve', '--chart-violet']
const stageColors = [...lavender, '--primary', '--warning', '--danger']
const stageRows = computed(() => STAGES.map((name, index) => ({
  name,
  count: Number(props.summary?.by_stage?.[name]) || 0,
  color: stageColors[index],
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

  const values = props.summary?.[distributionMode.value === 'type' ? 'by_type' : 'by_grade'] || {}
  const data = Object.entries(values).map(([name, count]) => ({ name, value: Number(count) || 0 }))
  distributionChart.setOption({
    animationDuration: 380,
    color: [token('--primary'), ...lavender.map(token).reverse()],
    textStyle: { fontFamily, fontSize: 12, color: textColor },
    tooltip: { trigger: 'item', renderMode: 'richText', formatter: '{b}：{c} 家（{d}%）', textStyle: { fontSize: 12 } },
    legend: {
      orient: 'vertical', right: '5%', top: 'center', itemWidth: 9, itemHeight: 9,
      icon: 'circle', itemGap: 17,
      textStyle: { fontFamily, fontSize: 12, color: textColor },
      formatter: (name) => `${name}    ${values[name] ?? 0}`,
    },
    series: [{
      type: 'pie', radius: ['53%', '75%'], center: ['30%', '50%'],
      avoidLabelOverlap: true, label: { show: false }, labelLine: { show: false },
      itemStyle: { borderColor: surface, borderWidth: 2 },
      emphasis: { scaleSize: 5, label: { show: false } },
      data,
    }],
    graphic: [{
      type: 'group', left: '30%', top: 'center', bounding: 'raw',
      children: [
        { type: 'text', left: 'center', top: -22, style: { text: String(total.value), fill: token('--text-primary'), font: `600 24px ${fontFamily}`, align: 'center' } },
        { type: 'text', left: 'center', top: 15, style: { text: '供应商', fill: textColor, font: `12px ${fontFamily}`, align: 'center' } },
      ],
    }],
  }, { notMerge: true })
  resize()
}

function resize() {
  distributionChart?.resize()
}

onMounted(() => {
  distributionChart = init(distributionElement.value)
  distributionChart.on('click', params => {
    const values = props.summary?.[distributionMode.value === 'type' ? 'by_type' : 'by_grade'] || {}
    if (!props.loading && Object.hasOwn(values, params.name) && Number(params.value) > 0) {
      emit(distributionMode.value === 'type' ? 'navigate-type' : 'navigate-grade', params.name)
    }
  })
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
          <li v-for="stage in stageRows" :key="stage.name">
            <button type="button" class="stage-row" :disabled="!stage.count" :aria-label="`${stage.name} ${stage.count} 家`" @click="emit('navigate-stage', stage.name)">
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
      <div class="chart-body">
        <div ref="distributionElement" class="chart-canvas" role="img" :aria-label="`供应商按${distributionMode === 'type' ? '类别' : '等级'}分布环形图`" :class="{ 'chart-dimmed': !hasData || loading }"></div>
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
.chart-canvas { width: 100%; height: 172px; }
.stage-chart-body { min-height: 180px; padding-inline: 14px; }
.stage-bars { display: grid; gap: 3px; margin: 0; padding: 2px 0; list-style: none; }
.stage-row { display: grid; grid-template-columns: 4em minmax(0, 1fr); align-items: center; gap: 12px; width: 100%; height: 21px; padding: 0; border: 0; border-radius: 4px; background: transparent; color: var(--text-secondary); text-align: left; font-size: 12px; }
.stage-row:hover:not(:disabled) { background: var(--row-hover); }
.stage-row:disabled { opacity: 1; cursor: default; }
.stage-name { white-space: nowrap; }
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
