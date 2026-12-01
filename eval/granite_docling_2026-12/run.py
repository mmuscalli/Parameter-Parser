import sys,time,json,os,torch
from pathlib import Path
os.environ["HF_HUB_OFFLINE"]="1"
from PIL import Image
from transformers import AutoProcessor, AutoModelForImageTextToText
size,prompt,tag=sys.argv[1],sys.argv[2],sys.argv[3]; names=sys.argv[4:]
out=Path("out")/f"{size}_{tag}"; out.mkdir(parents=True,exist_ok=True)
proc=AutoProcessor.from_pretrained(f"models/{size}"); t=time.time()
model=AutoModelForImageTextToText.from_pretrained(f"models/{size}",dtype=torch.bfloat16).to("mps").eval()
print("loaded",round(time.time()-t,1),"s",flush=True)
for n in names:
    if (out/f"{n}.json").exists(): continue
    im=Image.open(f"pages/{n}.png").convert("RGB")
    msg=[{"role":"user","content":[{"type":"image","image":im},{"type":"text","text":prompt}]}]
    x=proc.apply_chat_template(msg,add_generation_prompt=True,tokenize=True,return_dict=True,return_tensors="pt").to("mps",dtype=torch.bfloat16)
    t=time.time()
    with torch.no_grad(): y=model.generate(**x,max_new_tokens=8192,do_sample=False)
    torch.mps.synchronize(); s=time.time()-t; new=y[0,x["input_ids"].shape[1]:]
    d=proc.decode(new,skip_special_tokens=False).removesuffix(proc.tokenizer.eos_token)
    (out/f"{n}.dclg").write_text(d); json.dump(dict(sec=round(s,1),in_tok=int(x["input_ids"].shape[1]),out_tok=len(new),size=im.size,mem_gb=round(torch.mps.driver_allocated_memory()/1e9,1)),open(out/f"{n}.json","w"))
    print(n,open(out/f"{n}.json").read(),flush=True); torch.mps.empty_cache()
