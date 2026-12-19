<script setup lang="ts">
import type { State } from '~/utils/processEditor';
const props=defineProps<{state:State; kind:'units'|'budgets'; ids?:number[]; single?:boolean; label:string; disabled?:boolean; omit?:number}>();
const emit=defineEmits<{change:[ids:number[]]}>();
const rows=computed(()=>props.state[props.kind].map(item=>({
  id:item.id,name:item.name,subtitle:'year' in item?[item.year && !item.name.includes(String(item.year))?item.year:null,'B'+item.id].filter(Boolean).join(' · '):'#'+item.id
})));
const options=computed(()=>rows.value.filter(r=>!props.ids?.includes(r.id) && r.id!==props.omit));
function add(id:number) {
  if (props.ids?.includes(id)) return;
  emit('change',props.single?[id]:[...props.ids || [],id]);
}
function name(id:number) {
  const row=rows.value.find(r=>r.id===id);
  return row?row.name+' · '+row.subtitle:'Nicht mehr aktiv · #'+id;
}
</script>
<template>
  <div class="pe-lookup">
    <AutocompleteChoice
      v-if="!disabled" :model-value="null" :label="label" :options="options"
      :kind="kind==='budgets'?'budget':undefined" first-on-enter clear-on-select
      :placeholder="kind==='budgets'?'Budget suchen …':'Organisationseinheit suchen …'" @select="add($event.id)"/>
    <div v-for="id in ids" :key="id" class="pe-row pe-selected">
      <span>{{ name(id) }}</span>
      <button v-if="!disabled" type="button" class="pe-link pe-danger pe-end" :aria-label="name(id)+' entfernen'" @click="emit('change',ids!.filter(i=>i!==id))"><AppIcon name="trash"/></button>
    </div>
  </div>
</template>
