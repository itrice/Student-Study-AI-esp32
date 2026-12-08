# 学习后端：局域网入口（dev）

设备（ESP32）需要直接访问学习后端，而：

- `192.168.1.66:8080` 是 **prod 前端**，代理到 prod 后端，**没有** `/api/eink/audio` 音频路由；
- dev 后端只有 `.home.arpa` 域名入口，ESP32 的 DNS 解析不了。

## 当前做法

把 dev 前端那个**已有**的 ClusterIP Service 改成 NodePort：

```powershell
kubectl patch svc student-study-ai-agent-frontend -n student-study-ai-agent-frontend-dev `
  --type=json --patch-file deploy/k3s/study-backend/dev-nodeport-patch.json
```

结果：`http://192.168.1.66:30081` → dev 前端 → dev 后端。

验证：

```powershell
curl.exe -s "http://192.168.1.66:30081/api/home/summary"
curl.exe -s -o t.ogg "http://192.168.1.66:30081/api/eink/audio?subject=chinese&id=4818"
```

音频应为 **OGG / Opus / 单声道 / 24000 Hz**（设备只支持单声道 Opus）。

## 踩过的坑

1. **新建 Service 的端口不生效**：新建的 LoadBalancer(8081) 和 NodePort(30081) 在节点上都被拒绝，
   而已有的 NodePort（32252/32275/31552）正常。最后把**已有**的 Service 改类型才生效。
2. **dev 后端需要重启**才能加载新路由（`node src/server.js` 没有热重载）：
   `kubectl rollout restart deploy/student-study-ai-agent -n student-study-ai-agent-dev`
3. 用 Host 头（`Host: student-study-ai-agent-frontend-dev.home.arpa`）也能直达 dev，
   但设备播放音频用的是固定 HTTP 客户端、加不了自定义头，所以必须有直连端口。

## 回滚

```powershell
kubectl patch svc student-study-ai-agent-frontend -n student-study-ai-agent-frontend-dev `
  --type=json -p '[{"op":"replace","path":"/spec/type","value":"ClusterIP"},{"op":"remove","path":"/spec/ports/0/nodePort"}]'
```
