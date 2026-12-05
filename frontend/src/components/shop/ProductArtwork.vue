<script setup lang="ts">
defineProps<{ name: string; compact?: boolean }>()
</script>

<template>
  <div class="product-artwork" :class="{ compact }" role="img" :aria-label="`${name}，暂无商品图片`">
    <span class="artwork-index">SIX / OBJECTS</span>
    <div class="artwork-shape"><span>{{ name.slice(0, 1) }}</span></div>
    <span class="artwork-caption">拾物 · 商品暂无图片</span>
  </div>
</template>

<style scoped>
.product-artwork{position:relative;display:flex;align-items:center;justify-content:center;min-height:250px;overflow:hidden;background:#eceee7;color:#294b40;isolation:isolate}.product-artwork::before{content:'';position:absolute;width:70%;height:70%;border:1px solid #cbd3c7;border-radius:50%;transform:translate(25%,28%);z-index:-1}.artwork-index{position:absolute;top:22px;left:22px;font-size:10px;font-weight:600;letter-spacing:2px}.artwork-shape{display:grid;place-items:center;width:110px;height:140px;background:#d6dece;border-radius:55% 55% 30% 30%;transform:rotate(-8deg);box-shadow:20px 23px 0 -12px #c7cfbf}.artwork-shape span{font-size:50px;font-family:Georgia,'Songti SC',serif;transform:rotate(8deg);opacity:.7}.artwork-caption{position:absolute;bottom:20px;left:22px;font-size:10px;letter-spacing:1px;color:#647467}.compact{min-height:88px;aspect-ratio:1;max-width:100px;border-radius:10px}.compact .artwork-index,.compact .artwork-caption{display:none}.compact .artwork-shape{width:43px;height:54px}.compact .artwork-shape span{font-size:22px}
</style>
