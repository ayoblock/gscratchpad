# Android 工程化与发布

> 命令均在 `android/` 下执行。功能说明见 [ANDROID_IMPLEMENTATION.md](ANDROID_IMPLEMENTATION.md)，概览与安装见根目录 [README](../README.md)。

## 1. 工具链

| 项 | 取值 |
|---|---|
| Gradle | 9.9.1（wrapper 锁定同版本） |
| AGP | 9.5.1（内置 Kotlin，不再 apply `org.jetbrains.kotlin.android`） |
| Compose | `org.jetbrains.kotlin.plugin.compose` 2.2.10 + `compose-bom 2025.10.01` |
| Kotlin | 由 AGP 内置（KGP 随 AGP） |
| JDK | 21（编译目标 Java 17） |
| compileSdk / targetSdk / minSdk | 36 / 36 / 26 |
| 构建工具 | build-tools 36.0.0，platform-tools 含 adb |
| 覆盖率工具 | JaCoCo 0.8.12（`isIncludeNoLocationClasses`，排除 `jdk.internal.*`） |

**命令执行纪律**：

- 一律用 `bash gradlew <task>`（或 `sh gradlew`）。
- 所有 gradle 命令显式带 `ANDROID_HOME=<Android SDK 路径> GRADLE_USER_HOME=<Gradle 缓存目录>`（本机 `local.properties` 未落盘，缺 `ANDROID_HOME` 会报 `SDK location not found`）。
- 完整形态：`ANDROID_HOME=<Android SDK 路径> GRADLE_USER_HOME=<Gradle 缓存目录> bash gradlew :app:coverageGate :app:lintRelease`

## 2. 变体与 ABI

| 项 | 取值 |
|---|---|
| 变体 | `debug`、`release` |
| ABI splits | `arm64-v8a`（必选）、`x86_64`（模拟器）；`isUniversalApk = false` |
| `jniLibs.useLegacyPackaging` | `false`（`lib/` 在 APK 内保持未压缩，直接 mmap） |

## 3. Release 构建

| 开关 | 取值 |
|---|---|
| `isMinifyEnabled` | `true`（R8，`proguard-android-optimize.txt` + `app/proguard-rules.pro`） |
| `isShrinkResources` | `true` |
| 签名 | 存在 `android/keystore.properties` 时用 upload key；否则退回 debug 签名 |

`app/proguard-rules.pro` 保留项：

| 保留 | 原因 |
|---|---|
| `@JavascriptInterface` 注解方法 | 预览桥；被 R8 改名后 WebView 调用失效 |
| `PreviewHost$attach$2$1` | 匿名内部类承载 `onReady` 回调 |
| `android.webkit.WebView`、`WebSettings` 相关反射面 | 平台 API 反射调用 |
| `SourceFile` / `LineNumberTable` | 崩溃栈可定位（`-keepattributes`） |

## 4. 包体预算

预算 12 MB（APK 压缩后体积）；release 两 ABI 各约 3.5 MB，约占预算 27%。

APK 内部构成（arm64-v8a，未压缩条目长度合计）：

| 分组 | 大小 | 主要内容 |
|---|---|---|
| `assets/` | 4,727 KB | `vendor/js/mermaid.min.js` 3,258 KB、`katex.min.js` 269 KB、`markdown-it.min.js` 121 KB、KaTeX 字体 |
| `classes*.dex` | 1,758 KB | 应用 + Compose + WebKit + androidx |
| `res/` | 82 KB | 自适应图标、主题、规则 XML |
| `lib/` | 10 KB | `libandroidx.graphics.path.so` |
| `META-INF` / 其他 | 109 KB | 签名与清单 |

Mermaid 为体积主项，按需加载已实现（`MarkdownFeatures.hasMermaid` 为 false 时不注入），资源本身仍随包分发。

## 5. 权限与隐私

| 项 | 说明 |
|---|---|
| 存储权限 | Android 11+ 用 `MANAGE_EXTERNAL_STORAGE`；低版本动态申请 `READ/WRITE_EXTERNAL_STORAGE`（maxSdkVersion 29）+ `requestLegacyExternalStorage="true"` |
| 网络 | `INTERNET` 仅用于用户显式触发的 WebDAV 备份与多端同步，其余路径不发起网络请求 |
| 备份 | `android:allowBackup="false"` + `dataExtractionRules` / `fullBackupContent` 全库排除 |
| 导出 | 仅应用内备份与 PDF（`PrintManager.print`） |
| 崩溃监控 | 不接第三方 SDK；`recovery/` 与日志留在私有目录 |

## 6. Lint

| 项 | 说明 |
|---|---|
| 任务 | `gradle :app:lintRelease` |
| 结论 | 0 error |
| 显式忽略（`app/lint.xml`） | `ObsoleteSdkInt`（`mipmap-anydpi-v26` 目录）、`OldTargetApi`、`GradleDependency` / `NewerVersionAvailable`、`ObsoleteLintCustomCheck` |

报告：`app/build/reports/lint-results-release.html` 与 `.sarif`。改注解后须 `gradle :app:lintRelease --rerun-tasks` 强制重算报告。

## 7. 质量门禁（Gradle 任务）

| 任务 | 作用 |
|---|---|
| `:app:testDebugUnitTest` | JVM 单测 |
| `:app:jacocoDebugUnitTest` | 覆盖率 HTML/XML |
| `:app:coverageGate` | domain 层行覆盖 ≥80%，否则构建失败 |
| `:app:lintRelease` | 0 error 才允许发版 |
| `:app:assembleRelease` | R8 + 资源收缩 + ABI splits |
| `:app:verifyReleaseBudget` | 每个 release APK ≤12 MB |
| `:app:connectedDebugAndroidTest` | 仪器 UI 冒烟（需模拟器或真机） |

JaCoCo 取类的目录必须是 `intermediates/built_in_kotlinc/debug/compileDebugKotlin/classes`。

## 8. CI

工作流：[`.github/workflows/android-ci.yml`](../.github/workflows/android-ci.yml)。

| Job | 步骤 |
|---|---|
| `unit-lint-release` | JDK 21 + `setup-android`（platform 36 / build-tools 36.0.0）→ `testDebugUnitTest` + `coverageGate` → `lintRelease` → `assembleRelease` + `verifyReleaseBudget` → 上传 APK、覆盖率、lint、单测结果 |
| `instrumented` | 开 KVM → `reactivecircus/android-emulator-runner`（API 36、x86_64、pixel_6）→ `connectedDebugAndroidTest` → 上传 `androidTest-results` |

发版签名：在 CI secrets 生成 `android/keystore.properties`（`storeFile`/`storePassword`/`keyAlias`/`keyPassword`），`app/build.gradle.kts` 检测到该文件即切换 upload key。本地无该文件时用 debug 签名。

## 9. 复现命令

```bash
cd android

# 单测 + 覆盖门禁
gradle :app:testDebugUnitTest :app:coverageGate

# Lint
gradle :app:lintRelease

# Release（R8 + 资源收缩 + splits）+ 包体预算
gradle :app:assembleRelease :app:verifyReleaseBudget

# 一站式发版：构建 + 包体核验 + 按规范命名汇入 android/dist/ + 清旧包
gradle :app:stageRelease

# 仪器 UI 冒烟（需 emulator-5554 在线）
gradle :app:connectedDebugAndroidTest
```

### 9.1 每轮出包纪律

```bash
gradle :app:assembleDebug :app:stageRelease
# 产物
#   app/build/outputs/apk/debug/app-x86_64-debug.apk               （模拟器 install -r，不交付）
#   android/dist/scratchpad-arm64-v8a-release-<versionName>.apk    （真机，交付）
#   android/dist/scratchpad-x86_64-release-<versionName>.apk       （模拟器，交付）
# 安装（绝对路径，交用户自行执行）
adb install -r android/dist/scratchpad-arm64-v8a-release-<versionName>.apk
adb install -r android/dist/scratchpad-x86_64-release-<versionName>.apk
```

版本与产物命名：`appVersionName` / `appVersionCode` 为唯一来源（`app/build.gradle.kts`）；release 经 `androidComponents.onVariants` 新版 Variant API 设置 `output.outputFileName`，命名 `scratchpad-<abi>-release-<versionName>.apk`；`stageRelease` 自动清理 `dist/` 旧版本包，只保留本次版本。交付目录为 `android/dist/`，debug 包不作交付。交付时给出两个规范命名 release 包的绝对路径、体积与 badging 的 `versionCode/versionName`，并附每个 ABI 的 `adb install -r` 命令（不代替用户安装）。

### 9.2 打包脱敏纪律

**规范：打包 APK 时进行脱敏——不将测试用文档、测试用 WebDAV 地址一起打包。**

- 测试 WebDAV 地址/账号只经 `runAction` 意图参数与设备端 SharedPreferences 传入，禁止硬编码进任何源码、资源与打包资产；源码中 WebDAV 示例只允许 `dav.example.com` 占位。
- 测试文档不放 `src/main/assets` 与 `res`；golden 语料放在 `src/debug/assets/golden/`，只随 debug 包合并，release 天然不含。
- 每轮出包必跑脱敏校验（未 PASS 不交付）：

```bash
pwsh scripts/verify_apk_sanitize.ps1 app/build/outputs/apk/release/app-*.apk
# 结构检查：release 内不得存在 golden/ 资产；文本检查测试 WebDAV / 账号 / 测试文档标记，
# 任一命中即 FAIL（exit 1）。assets/vendor/** 三方库跳过文本扫描。
```

## 10. 调试自检入口

```bash
# 页面就绪后直接打开某个面板 / 执行某个动作
adb shell am start -n io.github.gscratchpad/.MainActivity --es openDoc <id> --es openPanel palette
adb shell am start -n io.github.gscratchpad/.MainActivity --es openDoc <id> --es runAction share

# 常用自检动作
--es runAction selfCheckFind          # 查找替换、仅选区、一次撤销
--es runAction selfCheckEdit          # 编辑栏、选区浮栏、手柄、撤销重做
--es runAction selfCheckGolden        # 跨端金标准语料渲染指纹（debug 包）
--es runAction cloudSelfCheck         # WebDAV 上传/回读校验
--es runAction safSelfCheck           # SAF 字节保真 / 枚举 / 断电基线
```

注意 `singleTask`：Activity 在栈顶时新 extras 不会走 `onCreate`，须先 `am force-stop` 再 `am start`。`runAction` 与 `openPanel` 受真机 Panel 焦点限制，交互落点仍需真机目视确认。
