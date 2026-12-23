<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use } from 'echarts/core'
import { FunnelChart, PieChart } from 'echarts/charts'
import { GraphicComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

use([FunnelChart, PieChart, GraphicComponent, LegendComponent, TooltipComponent, CanvasRenderer])

const props = defineProps({
  summary: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})

const stageElement = ref(null)
const distributionElement = ref(null)
const distributionMode = ref('type')
const stages = ['初次寻源', '资质初审', '打样评测', '商务议价', '合格准入', '观察整改', '冻结停用']
const stageColors = ['#a8cdc6', '#83b9ae', '#62a18f', '#438975', '#2b7167', '#d2a05a', '#94a1ac']
const palette = ['#2b7167', '#6b9d91', '#a6c5b7', '#d0ac72', '#839bab']
const fontFamily = 'Inter, "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
const total = computed(() => Number(props.summary?.total) || 0)
const hasData = computed(() => total.value > 0)
let stageChart
let distributionChart
let observer
let destroyed = false

function draw() {
  if (destroyed || !stageChart || !distributionChart) return
  const stageCounts = props.summary?.by_stage || {}
  stageChart.setOption({
    animationDuration: 380,
    textStyle: { fontFamily, fontSize: 12, color: '#536470' },
    tooltip: { trigger: 'item', renderMode: 'richText', formatter: '{b}：{c} 家', textStyle: { fontSize: 12 } },
    series: [{
      type: 'funnel',
      top: 10,
      bottom: 10,
      left: '13%',
      width: '53%',
      min: 0,
      max: Math.max(1, ...Object.values(stageCounts).map(Number)),
      minSize: '7%',
      maxSize: '100%',
      sort: 'none',
      gap: 5,
      label: { position: 'right', formatter: '{b}   {c}', fontSize: 12, color: '#526270' },
      labelLine: { length: 12, lineStyle: { color: '#c2cdd1' } },
      itemStyle: { borderWidth: 0, opacity: 0.96 },
      emphasis: { label: { fontSize: 12, fontWeight: 600 }, itemStyle: { opacity: 1 } },
      data: stages.map((name, index) => ({ name, value: Number(stageCounts[name]) || 0, itemStyle: { color: stageColors[index] } })),
    }],
  }, { notMerge: true })

  const values = props.summary?.[distributionMode.value === 'type' ? 'by_type' : 'by_grade'] || {}
  const data = Object.entries(values).map(([name, count]) => ({ name, value: Number(count) || 0 }))
  distributionChart.setOption({
    animationDuration: 380,
    color: palette,
    textStyle: { fontFamily, fontSize: 12, color: '#536470' },
    tooltip: { trigger: 'item', renderMode: 'richText', formatter: '{b}：{c} 家（{d}%）', textStyle: { fontSize: 12 } },
    legend: {
      orient: 'vertical', right: '5%', top: 'center', itemWidth: 9, itemHeight: 9,
      icon: 'circle', itemGap: 17,
      textStyle: { fontFamily, fontSize: 12, color: '#526270' },
      formatter: (name) => `${name}    ${values[name] ?? 0}`,
    },
    series: [{
      type: 'pie', radius: ['53%', '75%'], center: ['30%', '50%'],
      avoidLabelOverlap: true, label: { show: false }, labelLine: { show: false },
      itemStyle: { borderColor: '#fff', borderWidth: 4, borderRadius: 4 },
      emphasis: { scaleSize: 5, label: { show: false } },
      data,
    }],
    graphic: [{
      type: 'group', left: '30%', top: 'center', bounding: 'raw',
      children: [
        { type: 'text', left: 'center', top: -22, style: { text: String(total.value), fill: '#203f52', font: `600 28px ${fontFamily}`, align: 'center' } },
        { type: 'text', left: 'center', top: 15, style: { text: '供应商', fill: '#7c8a94', font: `12px ${fontFamily}`, align: 'center' } },
      ],
    }],
  }, { notMerge: true })
  resize()
}

function resize() {
  stageChart?.resize()
  distributionChart?.resize()
}

onMounted(() => {
  stageChart = init(stageElement.value)
  distributionChart = init(distributionElement.value)
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(resize)
    observer.observe(stageElement.value)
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
  stageChart?.dispose()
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
      <div class="chart-body">
        <div ref="stageElement" class="chart-canvas" role="img" aria-label="供应商按合作阶段分布漏斗图" :class="{ 'chart-dimmed': !hasData || loading }"></div>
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
.dashboard-charts { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
.chart-card { min-width: 0; overflow: hidden; }
.chart-heading { padding-bottom: 0; min-height: 71px; }
.chart-caption { margin: 6px 0 0; font-size: 12px; color: #7c8a94; line-height: 1.5; }
.chart-context { font-size: 12px; color: #7c8a94; }
.chart-body { position: relative; padding: 2px 14px 13px; }
.chart-canvas { width: 100%; height: 220px; }
.chart-dimmed { opacity: 0.15; }
.chart-overlay { position: absolute; inset: 0; display: grid; place-items: center; color: #7c8a94; font-size: 14px; pointer-events: none; }
.chart-switch { display: inline-flex; border: 1px solid #e0e7e9; background: #f5f7f7; border-radius: 7px; padding: 3px; }
.chart-switch button { border: 0; background: transparent; padding: 5px 12px; border-radius: 4px; color: #71808a; font: inherit; font-size: 12px; cursor: pointer; line-height: 1.5; }
.chart-switch button.active { background: #fff; color: #2b7167; font-weight: 600; box-shadow: 0 1px 3px #203f5210; }
.chart-switch button:focus-visible { outline: 2px solid #2b7167; outline-offset: 2px; }
@media (max-width: 900px) { .dashboard-charts { grid-template-columns: 1fr; } }
</style>
