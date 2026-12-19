<script setup lang="ts">
import { monitoringStages, scaleMaximum, sliderBounds, thresholdError, type BudgetPolicy, type StageKey } from '~/utils/budgetMonitoring';

const props = defineProps<{ policy: BudgetPolicy }>();
const emit = defineEmits<{ change: [key: StageKey, value: string] }>();
const rail = ref<HTMLElement>();
const width = ref(0);
let observer: ResizeObserver | undefined;
onMounted(() => {
  observer = new ResizeObserver(entries => { width.value = entries[0]!.contentRect.width; });
  observer.observe(rail.value!);
});
onBeforeUnmount(() => observer?.disconnect());

// Freeze the scale during a drag so that the red handle stays under the pointer.
const drag = ref<{ id: number; key: StageKey; max: number; startX: number; startValue: number; rows: Map<StageKey, number> }>();
const max = computed(() => drag.value?.max ?? scaleMaximum(Number(props.policy.red)));
const ticks = computed(() => {
  const count = max.value > 99999 || width.value < 260 ? 1 : max.value > 999 || width.value < 440 ? 2 : 5;
  return Array.from({ length: count + 1 }, (_, i) => Math.round(i * max.value / count * 100) / 100);
});
const pins = computed(() => {
  if (!props.policy.enabled || thresholdError(props.policy)) return [];
  let previous = -Infinity, level = 0;
  return monitoringStages.filter(stage => props.policy[stage.flag]).map(stage => {
    const value = Number(props.policy[stage.key]);
    const fraction = value / max.value;
    const x = fraction * width.value;
    // Stack close handles above the rail, keeping each one exactly over its own threshold.
    level = drag.value?.rows.get(stage.key) ?? (x - previous < 34 ? level + 1 : 0);
    previous = x;
    const label = value.toLocaleString('de-DE') + ' %';
    const half = label.length * 4;
    return { ...stage, value, label, half, x, level, left: fraction * 100 + '%', ...sliderBounds(props.policy, stage.key, max.value) };
  });
});
const levels = computed(() => Math.max(0, ...pins.value.map(pin => pin.level)));
const labels = computed(() => {
  const overlap = pins.value.some((pin, index) => {
    const previous = pins.value[index - 1];
    return previous && pin.x - previous.x < pin.half + previous.half + 4;
  });
  return overlap ? pins.value.filter(pin => pin.key === drag.value?.key) : pins.value;
});

function change(key: StageKey, value: number) {
  const bounds = sliderBounds(props.policy, key, max.value);
  const next = Math.min(bounds.max, Math.max(bounds.min, Math.round(value * 100) / 100));
  emit('change', key, String(next).replace('.', ','));
}

function start(event: PointerEvent, key: StageKey) {
  if (drag.value || event.button !== 0 || !event.isPrimary) return;
  const target = event.currentTarget as HTMLElement;
  target.focus({ preventScroll: true });
  target.setPointerCapture(event.pointerId);
  drag.value = {
    id: event.pointerId, key, max: max.value, startX: event.clientX, startValue: Number(props.policy[key]),
    rows: new Map(pins.value.map(pin => [pin.key, pin.level])),
  };
}
function move(event: PointerEvent) {
  const active = drag.value;
  if (!active || active.id !== event.pointerId || !width.value) return;
  const delta = (event.clientX - active.startX) * active.max / width.value;
  change(active.key, Math.abs(delta) < 0.5 ? active.startValue : Math.round(active.startValue + delta));
}
function stop(event: PointerEvent) {
  if (drag.value?.id === event.pointerId) drag.value = undefined;
}
function keyboard(event: KeyboardEvent, key: StageKey) {
  const value = Number(props.policy[key]);
  const step = event.shiftKey ? 5 : 1;
  const targets: Record<string, number> = {
    ArrowLeft: value - step, ArrowDown: value - step, ArrowRight: value + step, ArrowUp: value + step,
    Home: 0, End: max.value, PageDown: value - 5, PageUp: value + 5,
  };
  if (!Object.hasOwn(targets, event.key)) return;
  event.preventDefault();
  change(key, targets[event.key]!);
}
</script>

<template>
  <div class="scale" :style="{ '--rise': levels * 38 + 'px' }">
    <div ref="rail" class="rail">
      <div class="track" :class="{ active: pins.length }" aria-hidden="true">
        <span v-for="pin in pins" :key="pin.key" :class="pin.key" :style="{ left: pin.left }" />
      </div>
      <div class="ticks" aria-hidden="true">
        <span v-for="tick in ticks" :key="tick">{{ tick.toLocaleString('de-DE') }} %</span>
      </div>
      <strong
        v-for="pin in labels" :key="'label-' + pin.key" class="value" aria-hidden="true"
        :style="{ '--position': pin.left, '--edge': (pin.half - 12) + 'px' }">{{ pin.label }}</strong>
      <span
        v-for="pin in pins" :key="'line-' + pin.key" aria-hidden="true" class="connector"
        :class="pin.key" :style="{ left: pin.left, height: pin.level * 38 + 'px' }" />
      <div
        v-for="pin in pins" :key="pin.key" role="slider" tabindex="0"
        class="handle" :class="[pin.key, { dragging: drag?.key === pin.key }]"
        :style="{ left: pin.left, '--offset': pin.level * 38 + 'px' }"
        :aria-label="pin.title" :aria-valuemin="pin.min" :aria-valuemax="pin.max"
        :aria-valuenow="pin.value" :aria-valuetext="pin.label"
        @keydown="keyboard($event, pin.key)" @pointerdown="start($event, pin.key)" @pointermove="move"
        @pointerup="stop" @pointercancel="stop" @lostpointercapture="stop">
        <span aria-hidden="true" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.scale { padding:calc(38px + var(--rise)) 14px 43px; user-select:none; -webkit-user-select:none; font-variant-numeric:tabular-nums }
.rail { position:relative; height:14px }
.track { position:absolute; inset:0; border-radius:9px; overflow:hidden; background:var(--line) }
.track.active { background:#68b79a }
.track span { position:absolute; inset:0; background:var(--stage) }
.ticks { position:absolute; inset:calc(100% + 17px) 0 auto; display:flex; justify-content:space-between; color:var(--muted); font-size:11px }
.ticks span { width:0; display:flex; justify-content:center; white-space:nowrap }
.ticks span:last-child { justify-content:flex-end; transform:translateX(14px) }
.ticks span::before { content:""; position:absolute; top:-11px; height:6px; width:1px; background:var(--field-border) }
.ticks span:last-child::before { right:14px }
.handle { position:absolute; top:calc(50% - var(--offset)); transform:translate(-50%,-50%); touch-action:none; cursor:grab; display:grid; place-items:center; width:32px; height:38px; border-radius:9px }
.handle span { height:32px; width:25px; border:2px solid var(--stage); border-radius:9px; background:var(--surface); display:grid; place-items:center; box-shadow:0 2px 4px #18273c26 }
.handle span::before { content:""; width:6px; height:12px; border-inline:2px solid color-mix(in srgb,var(--stage) 65%,var(--heading)) }
.connector { position:absolute; width:2px; bottom:50%; transform:translateX(-1px); background:var(--stage); pointer-events:none }
.value { position:absolute; left:clamp(var(--edge),var(--position),100% - var(--edge)); bottom:calc(100% + 12px + var(--rise)); transform:translateX(-50%); color:var(--heading); font-size:12px; white-space:nowrap; pointer-events:none }
.handle:focus-visible { outline:2px solid var(--accent-text); outline-offset:1px }
.handle.dragging { cursor:grabbing; z-index:1 }
.handle:hover span,.handle.dragging span { box-shadow:0 0 0 4px color-mix(in srgb,var(--stage) 22%,transparent) }
</style>
