import {getLlama,LlamaChatSession} from '../.listing-model/node_modules/node-llama-cpp/dist/index.js'
import {createInterface} from 'node:readline'
import {fileURLToPath} from 'node:url'
const llama=await getLlama({gpu:'vulkan',build:'never'})
const model=await llama.loadModel({modelPath:fileURLToPath(new URL('../.listing-model/Qwen3-4B-Instruct-2507-Q4_K_M.gguf',import.meta.url))})
const context=await model.createContext({contextSize:8192})
const sequence=context.getSequence()
for await (const line of createInterface({input:process.stdin})){
  try{
    const {schema,system,input}=JSON.parse(line)
    const grammar=await llama.createGrammarForJsonSchema(schema)
    await sequence.clearHistory()
    const session=new LlamaChatSession({contextSequence:sequence,systemPrompt:system})
    try{
      const result=await session.prompt(input,{grammar,maxTokens:1900,temperature:0.55})
      console.log('OUTPUT '+JSON.stringify(grammar.parse(result)))
    }finally{session.dispose({disposeSequence:false})}
  }catch(e){console.log('ERROR '+e.message.slice(0,120))}
}
await llama.dispose()

