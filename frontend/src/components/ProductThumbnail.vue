<script setup lang="ts">
import { ref, watch } from 'vue'

const props = defineProps<{ src?: string | null; alt?: string }>()
const failed = ref(false)
const preview = ref(false)
watch(() => props.src, () => { failed.value = false; preview.value = false })
</script>

<template>
  <button v-if="src && !failed" class="thumbnail-button" type="button" :aria-label="`查看${alt || '商品'}大图`" @click.stop="preview = true">
    <img class="product-thumb" :src="src" :alt="alt || '商品图片'" loading="lazy" decoding="async" referrerpolicy="no-referrer" @error="failed = true" />
  </button>
  <div v-else class="thumb-empty">{{ src ? '加载失败' : '无图片' }}</div>
  <el-image-viewer v-if="preview && src" :url-list="[src]" teleported hide-on-click-modal @close="preview = false" />
</template>
