# Listing 文案模型

在「设置 → AI 模型」保存平台配置。导入商品后，后台依次读取图片、提取规格、生成文案，默认 1 版，最多同时处理 2 款。已完成的步骤会保存，重试时不重做。本机 Qwen 常驻，空闲 5 分钟后卸载。已有草稿可点「生成待处理项」。从「Listing 审核 → 产品表草稿 → 审核已生成 → AI 文案」查看版本。「生成 1 版」每次只出一版，需要对比时再点一次；「按要求优化为新版」以当前审核文案和优化要求生成。每次生成保留在当前浏览器的 SKU 和模板下。选中的内容写回审核字段，导出只使用终审值。

## OpenAI

在设置页选 OpenAI API，配置项目密钥或在后端环境配置 OPENAI_API_KEY。页面保存的密钥优先，使用当前 Windows 用户 DPAPI 加密，文件位于 %LOCALAPPDATA%\GigaListings\openai.dpapi。测试连接会调用一次 Responses API。请勿把密钥提交到 Git 或聊天中。生成时只选择有权限使用且支持结构化输出的模型。默认模型为 gpt-5-mini。

## 本机推理

本机已安装 Node、Vulkan 推理依赖和量化权重。迁移时在项目根目录运行以下 PowerShell，模型文件及依赖不进 Git。

~~~powershell
New-Item -ItemType Directory -Force .listing-model
npm install --prefix .listing-model node-llama-cpp@3.22.4
$file='.listing-model/Qwen3-4B-Instruct-2507-Q4_K_M.gguf'
Invoke-WebRequest 'https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf' -OutFile $file
if ((Get-FileHash $file).Hash -ne '3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597') { throw '模型校验失败' }
~~~

浴室柜和淋浴门按当前 Windows 用户 .codex/skills 下对应技能的 references/copywriting.md 及程序内栏目规则生成。模型输入包含商品描述、筛选出的规格和优化要求。图片识别文字和人工改过的规格一并作为依据，未能确认的字段可在审核页补填。检查橙色提示和原始资料，再确认导出。
