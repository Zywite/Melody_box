<template>
  <div class="sakura-container" v-if="active">
    <div
      v-for="petal in petals"
      :key="petal.id"
      class="sakura-petal"
      :style="{
        left: petal.left + '%',
        animationDelay: petal.delay + 's',
        '--duration': petal.duration + 's',
        width: petal.size + 'px',
        height: petal.size + 'px',
        opacity: petal.opacity,
      }"
    ></div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'

const active = ref(false)
const petals = ref([])
const petalCount = 6

function createPetal(id) {
  return {
    id,
    left: Math.random() * 100,
    delay: Math.random() * 10,
    duration: 12 + Math.random() * 12,
    size: 12 + Math.random() * 14,
    opacity: 0.2 + Math.random() * 0.35,
  }
}

function shouldAnimate() {
  if (document.hidden) return false
  if (typeof window === 'undefined') return false
  if (window.innerWidth < 768) return false
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    return false
  }
  return true
}

function onVisibilityChange() {
  active.value = shouldAnimate()
}

onMounted(() => {
  if (shouldAnimate()) {
    for (let i = 0; i < petalCount; i++) {
      petals.value.push(createPetal(i))
    }
    active.value = true
  }
  document.addEventListener('visibilitychange', onVisibilityChange)
})

onUnmounted(() => {
  document.removeEventListener('visibilitychange', onVisibilityChange)
})
</script>

<style>
.sakura-container {
  position: fixed;
  top: 0;
  left: 0;
  width: 100vw;
  height: 100vh;
  pointer-events: none;
  z-index: 9998;
  overflow: hidden;
  contain: strict;
}

.sakura-petal {
  position: absolute;
  top: -30px;
  background: radial-gradient(
    ellipse at center,
    rgba(255, 183, 197, 0.8) 0%,
    rgba(255, 158, 187, 0.4) 50%,
    transparent 70%
  );
  border-radius: 50% 0 50% 0;
  pointer-events: none;
  will-change: transform, opacity;
  animation: sakura-fall var(--duration, 14s) linear infinite;
}

@keyframes sakura-fall {
  0% {
    transform: translate3d(0, -10vh, 0) rotate(0deg);
    opacity: 0;
  }
  10% {
    opacity: 0.55;
  }
  50% {
    transform: translate3d(25px, 50vh, 0) rotate(360deg);
  }
  90% {
    opacity: 0.35;
  }
  100% {
    transform: translate3d(-15px, 110vh, 0) rotate(720deg);
    opacity: 0;
  }
}

@media (prefers-reduced-motion: reduce) {
  .sakura-container {
    display: none;
  }
}
</style>
