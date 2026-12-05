//! Advanced deterministic routing port with a coarse JSON boundary.
use regex::{Regex, RegexBuilder};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::OnceLock;

fn rx(s: &str) -> Regex { RegexBuilder::new(s).case_insensitive(true).build().expect("static regex") }
fn patterns() -> &'static [(&'static str, Regex)] {
    static P: OnceLock<Vec<(&'static str, Regex)>> = OnceLock::new();
    P.get_or_init(|| vec![
        ("coding", rx(r"\x60{3}|\b(code|c[oó]digo|coding|program(?:a|ar|aci[oó]n|ming)?|python|javascript|typescript|java|sql|html|css|bug|debug|depura(?:r)?|traceback|script|funci[oó]n|function|api|regex|terminal|powershell|docker|git|linux)\b")),
        ("writing", rx(r"\b(write|rewrite|redact[ae]?|redactar|draft|borrador|email|correo|carta|letter|art[ií]culo|article|essay|ensayo|resume|resumir|resumen|summary|summarize|traduc(?:e|ir)|translate|corrige el texto|proofread|tono|tone)\b")),
        ("reasoning", rx(r"\b(analy[sz]e|analysis|anali[zc]a(?:r)?|an[aá]lisis|compar(?:e|a|ar)|eval[uú]a(?:r)?|evaluate|razona(?:r|miento)?|reason|estrategia|strategy|arquitectura|architecture|trade-?offs|pros y contras|pros and cons|decisi[oó]n|decision|investiga(?:r)?|research|auditor[ií]a|audit|diseña(?:r)?|design)\b")),
    ])
}
fn classify(m: &str) -> &'static str { patterns().iter().find(|(_,p)| p.is_match(m)).map(|(t,_)| *t).unwrap_or("general") }
fn complexity(m: &str) -> &'static str {
    static S: OnceLock<Regex> = OnceLock::new();
    static C: OnceLock<Regex> = OnceLock::new();
    let s = S.get_or_init(|| rx(r"\b(architecture|arquitectura|refactor|migrate|migrar|audit|auditor[ií]a|security|seguridad|integrate|integrar|compare|comparar|trade-?offs|end-to-end|completo|completa|production|producci[oó]n|multi-?step|varios archivos|multiple files|plan de implementaci[oó]n)\b"));
    let c = C.get_or_init(|| rx(r"\b(and|y|además|also|then|después|luego)\b"));
    let mut n = 0;
    let words = m.split_whitespace().count();
    if words >= 120 { n += 1; } if words >= 350 { n += 1; }
    if c.find_iter(m).count() >= 3 { n += 1; }
    if m.as_bytes().windows(3).any(|w| w == [96,96,96]) || m.chars().count() >= 5000 { n += 1; }
    if s.is_match(m) { n += 1; }
    match n { 0=>"low",1=>"medium",2..=3=>"high",_=>"very_high" }
}
fn family(n: &str) -> String { n.split_once(':').map_or(n, |(a,_)| a).to_lowercase() }
fn key(n: &str) -> String { let n=n.to_lowercase(); if n.contains(':') {n} else {format!("{n}:latest")} }
fn model_names(v: &Value) -> Vec<String> {
    v.as_array().into_iter().flatten().filter_map(|x| x.as_str().map(str::to_owned).or_else(|| x.get("name").and_then(Value::as_str).map(str::to_owned))).collect()
}
pub fn route(input: &Value) -> Result<Value,String> {
    let msg=input.get("message").and_then(Value::as_str).ok_or("message must be a string")?;
    let task=match input.get("task_override") {
        None|Some(Value::Null)=>classify(msg),
        Some(v)=>{let t=v.as_str().ok_or("task_override must be a string or null")?; if !matches!(t,"coding"|"writing"|"reasoning"|"general"){return Err(format!("unsupported task: {t}"));} t}
    };
    let complexity=complexity(msg);
    let installed=model_names(input.get("installed").ok_or("installed is required")?);
    let metas=input.get("model_metadata").and_then(Value::as_array).cloned().or_else(||input.get("installed").and_then(Value::as_array).cloned()).unwrap_or_default();
    let mut metadata:HashMap<String,Value>=HashMap::new();
    for x in metas {if let Some(n)=x.get("name").and_then(Value::as_str){metadata.insert(key(n),x);}}
    let supports=|n:&str| { let c=metadata.get(&key(n)).and_then(|x|x.get("capabilities")).and_then(Value::as_array); c.is_none_or(|a|a.is_empty()||a.iter().any(|v|v.as_str()==Some("completion"))) };
    let chat:Vec<String>=installed.iter().filter(|n|supports(n)).cloned().collect();
    if let Some(over)=input.get("overrides").and_then(Value::as_object).and_then(|o|o.get(task)).and_then(Value::as_str) {
        if installed.iter().any(|n|key(n)==key(over)) && supports(over) {
            let mut candidates=vec![over.to_owned()]; candidates.extend(chat.iter().filter(|n|n.as_str()!=over).cloned()); candidates.truncate(8);
            return Ok(json!({"task":task,"complexity":complexity,"model":over,"fallback":false,"reason":"Modelo configurado para esta tarea.","candidates":candidates}));
        }
    }
    let prefs:&[&str]=match (task,complexity=="high"||complexity=="very_high") {
        ("coding",_)=>&["qwen2.5-coder","deepseek-coder","codellama","qwen2.5","gemma3"],
        ("writing",true)=>&["gemma3","llama3.2","qwen2.5"],
        ("writing",false)=>&["llama3.2","gemma3","qwen2.5"],
        ("reasoning",_)=>&["gemma3","qwen2.5","llama3.2"],
        _=>&["gemma3","qwen2.5","llama3.2"]
    };
    let mut ordered:Vec<String>=Vec::new();
    for p in prefs {ordered.extend(chat.iter().filter(|n|family(n)==*p).cloned());}
    let required=2048usize.max((msg.chars().count()+3)/4+1024);
    ordered.sort_by_key(|n|{
        let item=metadata.get(&key(n));
        let ctx=item.and_then(|x|x.get("context_length")).and_then(Value::as_u64).map(|v|v as usize);
        let fit=i32::from(ctx.is_none_or(|v|v>=required));
        let loaded=i32::from(item.and_then(|x|x.get("loaded")).and_then(Value::as_bool)==Some(true));
        let rank=prefs.iter().position(|p|family(n)==*p).unwrap_or(prefs.len());
        (fit,loaded,-(rank as i32))
    });
    let model=ordered.first().cloned(); ordered.truncate(8);
    let fallback=model.is_none();
    let reason=if fallback {"No hay un modelo preferido instalado: se usa el configurado."} else {"Modelo instalado preferido para esta tarea."};
    Ok(json!({"task":task,"complexity":complexity,"model":model,"fallback":fallback,"reason":reason,"candidates":ordered}))
}

#[cfg(test)]
mod tests {
 use super::*;
 #[test] fn task_and_complexity(){assert_eq!(classify("Redacta un script Python"),"coding");assert_eq!(complexity("hola"),"low");assert_eq!(complexity(&format!("architecture {}", "compare security production ".repeat(120))),"high");}
 #[test] fn metadata_filters_embeddings_and_prefers_loaded(){
  let v=json!({"message":"Corrige este script Python","installed":[{"name":"qwen2.5-coder:3b"},{"name":"qwen2.5:3b"},{"name":"embed:latest"}],"model_metadata":[{"name":"qwen2.5-coder:3b","capabilities":["completion"],"context_length":8192},{"name":"qwen2.5:3b","capabilities":["completion"],"context_length":8192,"loaded":true},{"name":"embed:latest","capabilities":["embedding"]}],"overrides":{}});
  let r=route(&v).unwrap(); assert_eq!(r["model"],"qwen2.5:3b"); assert_eq!(r["candidates"].as_array().unwrap().len(),2);
 }
}
