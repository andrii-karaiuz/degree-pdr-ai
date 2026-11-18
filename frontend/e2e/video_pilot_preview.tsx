// Browser-only harness. It is never imported by the application bundle.
import React from 'react';
import {createRoot} from 'react-dom/client';
import {TheoryPage} from '../src/components/TheoryPage';
import {ExplanationPanel} from '../src/components/ExplanationPanel';
import {Quiz} from '../src/components/Quiz';
import '../src/styles.css';
import '../src/redesign.css';
import '../src/categories.css';
import '../src/screens.css';
import '../src/learning.css';
import '../src/carousel.css';
import '../src/header.css';
import '../src/exam.css';
import '../src/theory.css';
import '../src/search-settings.css';
import '../src/appearance.css';

declare global {interface Window {videoPilotFixture?:{questionId:number;session:React.ComponentProps<typeof Quiz>['session']}}}
const params=new URLSearchParams(location.search);
const mode=location.hash.startsWith('#theory')?null:params.get('mode');
const fixture=window.videoPilotFixture;
const content=mode==='quiz'&&fixture?<Quiz session={fixture.session} pending={null} error="" onAnswer={()=>{}} onGo={()=>{}} onFinish={async()=>true} onResults={()=>{}} onLeave={()=>{}} onBookmark={()=>{}} bookmarkPending={false}/>:mode==='explanation'?<ExplanationPanel runId="rollback-preview" questionId={Number(params.get('question'))}/>:<TheoryPage/>;
createRoot(document.getElementById('root')!).render(<main id="main-content" style={{maxWidth:1000,margin:'auto',padding:12}}>{content}</main>);
