// Generated oscillator tones are optional and start only after a user gesture.
// Audio failures must never prevent an answer being saved.
let context:AudioContext|null=null;
export function prepareAnswerSound(){
  try {if(typeof AudioContext==='undefined')return;context??=new AudioContext();if(context.state==='suspended')void context.resume().catch(()=>{});}catch{/* Audio unavailable. */}
}
export function playAnswerSound(correct:boolean){
  try {if(!context||context.state!=='running')return;const o=context.createOscillator(),gain=context.createGain();o.connect(gain);gain.connect(context.destination);o.type='sine';o.frequency.value=correct?660:220;const t=context.currentTime;gain.gain.setValueAtTime(.0001,t);gain.gain.exponentialRampToValueAtTime(.07,t+.015);gain.gain.exponentialRampToValueAtTime(.0001,t+.17);o.start(t);o.stop(t+.18);o.onended=()=>{o.disconnect();gain.disconnect();};}catch{/* Silent fallback. */}
}
