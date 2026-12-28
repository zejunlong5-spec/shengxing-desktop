<template>
  <el-popover
    v-model:visible="visible"
    placement="bottom-start"
    :width="panelWidth"
    trigger="click"
    popper-class="letter-select-popper"
    :disabled="disabled"
    @show="resetOnOpen"
  >
    <template #reference>
      <div class="ls-trigger" :class="{ 'is-disabled': disabled }">
        <span class="ls-value" :class="{ 'is-placeholder': !selectedLabel }">
          {{ selectedLabel || placeholder }}
        </span>
        <span class="ls-arrow">▾</span>
      </div>
    </template>

    <div class="ls-panel">
      <div class="ls-search">
        <input
          v-model="keyword"
          class="ls-input"
          type="text"
          :placeholder="'搜索' + placeholder"
          @keydown.stop
        />
      </div>
      <div class="ls-body">
        <div v-if="groups.length" class="ls-index">
          <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" v-for="g in groups"
            :key="'i-' + g.letter"
            class="ls-index-item"
            @click.stop="jump(g.letter)"
          >{{ g.letter }}</span>
        </div>
        <div ref="listRef" class="ls-list">
          <template v-if="groups.length">
            <div
              v-for="g in groups"
              :key="g.letter"
              :ref="(el) => setGroupRef(g.letter, el)"
              class="ls-group"
            >
              <div class="ls-group-title">{{ g.letter }}</div>
              <div role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" v-for="opt in g.items"
                :key="opt.value"
                class="ls-option"
                :class="{ 'is-selected': opt.value === modelValue }"
                @click="choose(opt)"
              >
                {{ opt.label }}
              </div>
            </div>
          </template>
          <div v-else class="ls-empty">无匹配结果</div>
        </div>
      </div>
    </div>
  </el-popover>
</template>

<script setup>
import { computed, nextTick, ref } from 'vue'

const props = defineProps({
  modelValue: { type: String, default: '' },
  // [{ label, value, initial }]
  options: { type: Array, default: () => [] },
  placeholder: { type: String, default: '请选择' },
  disabled: { type: Boolean, default: false },
  panelWidth: { type: Number, default: 250 },
})
const emit = defineEmits(['update:modelValue', 'change'])

const visible = ref(false)
const keyword = ref('')
const listRef = ref(null)
const groupEls = ref({})

const selectedLabel = computed(() => {
  const hit = props.options.find((o) => o.value === props.modelValue)
  return hit ? hit.label : ''
})

const filtered = computed(() => {
  const k = keyword.value.trim().toLowerCase()
  if (!k) return props.options
  return props.options.filter(
    (o) => String(o.label).toLowerCase().includes(k) || String(o.value).toLowerCase().includes(k)
  )
})

const groups = computed(() => {
  const map = {}
  for (const o of filtered.value) {
    const letter = /^[A-Z]$/.test(o.initial || '') ? o.initial : '#'
    if (!map[letter]) map[letter] = []
    map[letter].push(o)
  }
  return Object.keys(map)
    .sort((a, b) => (a === '#' ? 1 : 0) - (b === '#' ? 1 : 0) || a.localeCompare(b))
    .map((letter) => ({ letter, items: map[letter] }))
})

function setGroupRef(letter, el) {
  if (el) groupEls.value[letter] = el
}

function jump(letter) {
  const el = groupEls.value[letter]
  if (el && listRef.value) listRef.value.scrollTop = el.offsetTop
}

function choose(opt) {
  emit('update:modelValue', opt.value)
  emit('change', opt.value)
  visible.value = false
  keyword.value = ''
}

// 打开时清空搜索并把当前选项滚到可见位置
function resetOnOpen() {
  keyword.value = ''
  nextTick(() => {
    const el = groupEls.value[initialOfSelected()]
    if (el && listRef.value) listRef.value.scrollTop = el.offsetTop
  })
}
function initialOfSelected() {
  const hit = props.options.find((o) => o.value === props.modelValue)
  return hit ? (/^[A-Z]$/.test(hit.initial || '') ? hit.initial : '#') : ''
}
defineExpose({ resetOnOpen })
</script>

<style scoped>
.ls-trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  box-sizing: border-box;
  height: 24px;
  min-width: 70px;
  padding: 0 8px;
  border: 1px solid var(--el-border-color, #dcdfe6);
  border-radius: 4px;
  background: var(--el-fill-color-blank, #fff);
  font-size: 12px;
  color: var(--el-text-color-regular, #606266);
  cursor: pointer;
  user-select: none;
}
.ls-trigger:hover { border-color: var(--el-color-primary, #409eff); }
.ls-trigger.is-disabled { background: #f5f7fa; color: #c0c4cc; cursor: not-allowed; }
.ls-value { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ls-value.is-placeholder { color: var(--el-text-color-placeholder, #a8abb2); }
.ls-arrow { margin-left: 4px; font-size: 10px; color: #a8abb2; flex-shrink: 0; }

.ls-panel { display: flex; flex-direction: column; }
.ls-search { padding-bottom: 6px; border-bottom: 1px solid #ebeef5; }
.ls-input {
  width: 100%;
  height: 28px;
  padding: 0 8px;
  border: 1px solid #dcdfe6;
  border-radius: 4px;
  outline: none;
  font-size: 12px;
}
.ls-input:focus { border-color: #409eff; }
.ls-body { display: flex; height: 260px; margin-top: 4px; }
.ls-list {
  position: relative;
  flex: 1;
  overflow-y: auto;
  padding-right: 4px;
}
.ls-group-title {
  position: sticky;
  top: 0;
  z-index: 1;
  padding: 2px 6px;
  background: #f5f7fa;
  color: #909399;
  font-size: 11px;
  font-weight: 600;
}
.ls-option {
  padding: 5px 8px;
  font-size: 12px;
  color: #303133;
  cursor: pointer;
  border-radius: 3px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ls-option:hover { background: #f0f7ff; }
.ls-option.is-selected { color: #409eff; font-weight: 600; background: #ecf5ff; }
.ls-empty { padding: 20px 0; text-align: center; color: #a8abb2; font-size: 12px; }
.ls-index {
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  gap: 1px;
  width: 20px;
  flex-shrink: 0;
  overflow-y: auto;
  border-right: 1px solid #ebeef5;
  padding-right: 2px;
}
.ls-index-item {
  font-size: 10px;
  line-height: 14px;
  text-align: center;
  color: #909399;
  cursor: pointer;
  border-radius: 3px;
}
.ls-index-item:hover { color: #fff; background: #409eff; }
</style>
