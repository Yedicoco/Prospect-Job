/* Prospection autonome — recherche et préparation automatisées.
   Règle absolue : aucun envoi commercial sans validation humaine explicite. */
let prospectorData={findings:[],send_queue:[],digest:null,digest_livraison:{},stats:{},autopilot:{actif:false,regles:[]},candidats_autopilot:[],config:{}};
async function loadProspector(){try{const r=await fetch('/api/prospector');if(r.ok)prospectorData=await r.json()}catch(e){}}
function prospectorPost(body){return post('/api/prospector',body).then(()=>loadProspector()).then(()=>{renderProspectorContent()})}
const findingLabels={nouveau:'Nouveau — à valider',a_verifier:'À vérifier',valide:'Validé — file d’envoi',programme:'Programmé',envoye_manuel:'Envoyé manuellement',rejete:'Rejeté',bloque:'Bloqué définitivement',exclu:'Exclu automatiquement'};
const niveauBadge=n=>badge(n==='A'?'PRET — niveau A':n==='B'?'Niveau B — à vérifier':n==='C'?'Niveau C — faible priorité':'Exclu');
function findingActions(f){
 const role=data.user?.role,lecture=role==='lecture',w=!lecture;
 const b=(action,label,cls='')=>w?`<button type="button" class="${cls}" data-finding="${f.id}" data-faction="${action}">${label}</button>`:'';
 if(['nouveau','a_verifier'].includes(f.statut))return b('valider','Valider','primary')+b('modifier_message','Modifier le message')+b('rejeter','Rejeter')+b('bloquer','Bloquer définitivement')+b('verifier','Demander une vérification');
 if(['valide','programme'].includes(f.statut))return b('envoyer_maintenant','Envoyer maintenant','primary')+b('programmer','Programmer l’envoi')+b('modifier_message','Modifier le message')+b('rejeter','Rejeter')+b('bloquer','Bloquer définitivement');
 if(f.statut==='envoye_manuel')return b('bloquer','Bloquer définitivement');
 return b('verifier','Rouvrir après vérification')+b('bloquer','Bloquer définitivement');
}
function findingRow(f){
 const contact=[f.email,f.tel,f.whatsapp?'WhatsApp '+f.whatsapp:''].filter(Boolean).join(' · ')||'Aucun contact direct';
 return `<div class="delivery"><strong>${esc(f.nom)}</strong> ${niveauBadge(f.niveau)} ${badge('Score '+Math.round(f.score)+'/100')} ${badge(findingLabels[f.statut]||f.statut)}
 <p>${esc(f.segment)} · ${esc(f.ville)}${f.zone?' · '+esc(f.zone):''} · <strong>${esc(contact)}</strong></p>
 <p class="sub">Besoin probable : ${esc(f.besoin_probable||'à qualifier')} · Source : ${esc(f.source_kind||'—')} · consultée le ${esc(f.source_date||'n.d.')}<br>Preuve : ${esc(f.source_extrait||f.signaux||'—')}${f.motif?'<br>Motif : '+esc(f.motif):''}${(f.risques||[]).length?'<br>⚠ '+esc(f.risques.join(' · ')):''}</p>
 ${f.message?`<details><summary>Message recommandé (${esc(f.message_langue||'fr')})</summary><div class="message">${esc(f.message)}</div><small>Le lien d’envoi n’apparaît qu’après « Envoyer maintenant » avec votre prénom de signature.</small></details>`:''}
 <div class="actions">${findingActions(f)}${f.source_url?`<a class="button" href="${safeUrl(f.source_url)}" target="_blank" rel="noopener noreferrer">Source ↗</a>`:''}${f.record_id?`<button data-detail="${f.record_id}">Fiche CRM ↗</button>`:''}</div></div>`;
}
function renderProspectorContent(){
 const d=prospectorData,s=d.stats||{},c=d.config||{},ap=d.autopilot||{actif:false,regles:[]};
 const admin=data.user?.role==='admin'||!data.user?.role;
 let html=heading('ASSISTANT COMMERCIAL AUTONOME','Prospection autonome.','Recherche, vérification, scoring et messages préparés — vous validez, jamais l’agent.',
  `<div class="actions"><button type="button" class="primary" data-prospector="run_cycle">Lancer une recherche</button>${admin?`<button type="button" data-prospector="digest_build">Générer le rapport du jour</button>`:''}</div>`);
 html+=`<div class="intro"><div><h3>Règle absolue : autonomie = recherche, pas envoi</h3><p>Aucun message commercial n’est envoyé sans votre validation explicite. Recherche web : <strong>${esc(c.recherche_web||'?')}</strong> · digest email : ${esc(c.digest_email||'?')} · WhatsApp : ${esc(c.digest_whatsapp||'?')} · envois : ${esc(c.envoi_reel||'?')} · cycle quotidien à ${esc(String(c.heure_cycle??8))}h (Casablanca).</p></div></div>`;
 html+=`<div class="stats">${[['Prospects trouvés aujourd’hui',s.trouves_aujourdhui??0],['Qualifiés A',s.qualifies_a??0],['En attente de validation',s.en_attente_validation??0],['Messages prêts',s.messages_prets??0],['Messages envoyés',s.envoyes??0],['Réponses reçues',s.reponses??0],['Taux de réponse',((s.taux_reponse??0)+'%')],['RDV obtenus',s.rdv??0],['Contacts bloqués',s.bloques??0],['Doublons évités',s.doublons_evites??0]].map(([t,n])=>`<div class="stat"><label>${t}</label><b>${esc(String(n))}</b></div>`).join('')}</div>`;
 if((s.alertes_conformite||[]).length)html+=`<div class="note">⚠ Alertes de conformité : ${s.alertes_conformite.map(esc).join(' · ')}</div>`;
 html+=`<div class="card"><div class="card-head"><h2>Rapport quotidien (Daily Digest)${d.digest?' — '+esc(d.digest.jour):''}</h2><small>Temps opérateur économisé (estimation) : ${esc(String(s.temps_economise_estime_min??0))} min</small></div>`;
 if(d.digest){const cpt=d.digest.comptes;html+=`<p class="sub">Trouvés : ${esc(String(cpt.trouves))} · Qualifiés A : ${esc(String(cpt.qualifies_a))} · Doublons évités : ${esc(String(cpt.doublons_evites))} · Invalides/rejetés : ${esc(String(cpt.invalides_rejetes))} · En attente : ${esc(String(cpt.en_attente_validation))} · Prêts : ${esc(String(cpt.messages_prets))}</p>`;
  if((d.digest.top||[]).length)html+=`<h3>Top prospects prioritaires</h3>${d.digest.top.map(p=>`<div class="delivery"><strong>${esc(p.nom)}</strong> ${niveauBadge(p.niveau)} ${badge('Score '+Math.round(p.score)+'/100')}<p>${esc(p.segment)} · ${esc(p.ville)} · besoin probable : ${esc(p.besoin_probable||'à qualifier')}</p><p class="sub">Source : ${esc(p.source_url||p.source_kind||'—')} · ${esc(p.source_date||'')}</p></div>`).join('')}`;
  if((d.digest.alertes||[]).length)html+=`<p class="sub">Alertes : ${d.digest.alertes.map(esc).join(' · ')}</p>`;
  if(admin)html+=`<div class="actions"><button type="button" data-prospector="digest_send">Envoyer le rapport sur mes canaux (admin)</button></div>`+(d.digest_livraison&&Object.keys(d.digest_livraison).length?`<small>Livraison : email ${esc(d.digest_livraison.email||'—')} · WhatsApp ${esc(d.digest_livraison.whatsapp||'—')}</small>`:'');
 }else html+='<div class="empty">Aucun rapport généré aujourd’hui. Le rapport est produit automatiquement chaque matin.</div>';
 html+='</div>';
 html+=`<div class="card"><div class="card-head"><h2>Prospects découverts (${(d.findings||[]).length})</h2><div class="actions"><button type="button" data-prospector="refresh">↻ Actualiser</button></div></div>${(d.findings||[]).length?d.findings.map(findingRow).join(''):'<div class="empty">Aucune découverte pour l’instant. Lancez une recherche ou attendez le cycle automatique.</div>'}</div>`;
 html+=`<div class="card"><h2>File d’envoi (${(d.send_queue||[]).length})</h2><p class="sub">Chaque envoi exige votre confirmation explicite. Preuve de consentement affichée ; les refus bloquent tout.</p>${(d.send_queue||[]).length?`<div class="table-wrap"><table><thead><tr><th>Prospect</th><th>Canal</th><th>Message final</th><th>Date prévue</th><th>Statut</th><th>Consentement</th><th>Résultat</th></tr></thead><tbody>${d.send_queue.map(q=>{const f=(d.findings||[]).find(x=>x.id===q.finding_id)||{};return `<tr><td><strong>${esc(f.nom||'Fiche '+q.finding_id)}</strong><small>${esc(f.segment||'')}</small></td><td>${esc(q.canal)}</td><td><details><summary>Voir</summary><div class="message">${esc(q.message)}</div></details></td><td>${esc(q.date_prevue||'—')}</td><td>${badge(findingLabels[q.statut]||q.statut)}</td><td>${esc(q.consentement_preuve||'non documenté')}</td><td>${esc(q.resultat||'—')}</td></tr>`}).join('')}</tbody></table></div>`:'<div class="empty">File vide. Validez un prospect pour l’y ajouter.</div>'}</div>`;
 html+=`<div class="card"><h2>Mode Auto-pilot ${ap.actif?badge('ACTIF — activation admin'):badge('Désactivé par défaut')}</h2><p class="sub">Même activé : seuls les prospects niveau A avec consentement valide sont éligibles ; plafonds stricts ; STOP prioritaire ; coupure en un clic.</p><ul>${(ap.regles||[]).map(r=>`<li>${esc(r)}</li>`).join('')}</ul>${admin?`<div class="actions">${ap.actif?'<button type="button" class="primary" data-autopilot="off">Couper l’Auto-pilot en un clic</button>':'<button type="button" data-autopilot="on">Activer l’Auto-pilot (confirmation requise)</button>'}</div>`:''}${(d.candidats_autopilot||[]).length?`<p class="sub">Éligibles potentiels : ${d.candidats_autopilot.map(x=>esc(x.nom)).join(', ')}</p>`:''}</div>`;
 html+=`<div class="card"><h2>ROI par source (MAD/h réel)</h2>${(s.roi_sources||[]).length?`<div class="table-wrap"><table><thead><tr><th>Source</th><th>Leads</th><th>Contrats</th><th>MAD encaissés</th><th>MAD/h</th></tr></thead><tbody>${s.roi_sources.slice(0,8).map(r=>`<tr><td>${esc(r.source||r.cle||'—')}</td><td>${esc(String(r.leads??r.total??0))}</td><td>${esc(String(r.contrats??0))}</td><td>${esc(String(r.mad_encaisses??0))}</td><td>${esc(String(r.mad_par_heure??'—'))}</td></tr>`).join('')}</tbody></table></div>`:'<div class="empty">Aucun encaissement enregistré : ROI à 0 tant qu’aucune facture réelle n’existe (principe existant).</div>'}</div>`;
 $('#content').innerHTML=html;
}
function renderProspector(){renderProspectorContent();loadProspector().then(renderProspectorContent)}
function findingModal(f,action){
 const heads={valider:'Valider le prospect',modifier_message:'Modifier le message',rejeter:'Rejeter le prospect',bloquer:'Bloquer définitivement',verifier:'Demander une vérification',envoyer_maintenant:'Envoyer maintenant — confirmation explicite',programmer:'Programmer l’envoi'};
 let body='';
 if(action==='valider')body=`<p>Le prospect rejoint la file d’envoi après validation. Vérifiez la source avant de valider.</p><label class="field">Segment<select name="segment">${['hotel','riad','restaurant','evenementiel','conciergerie','creche_ecole','clinique_senior','relocation_rh','agence_immo','commerce','nettoyage','construction','porteur_projet','entreprise','famille'].map(x=>`<option value="${x}" ${f.segment===x?'selected':''}>${x}</option>`).join('')}</select></label><label class="field">Canal<select name="canal"><option value="email">Email</option><option value="whatsapp">WhatsApp</option><option value="telephone">Téléphone</option></select></label>`;
 if(action==='modifier_message')body=`<p>Le message doit rester court, sans prix, délai, garantie ni disponibilité inventés, avec une formule de retrait.</p><label class="field">Message<textarea name="message" required minlength="40">${esc(f.message)}</textarea></label>`;
 if(action==='rejeter'||action==='bloquer')body=`<p>${action==='bloquer'?'Le blocage est définitif : le contact est ajouté au registre des refus sur tous les canaux.':'Le rejet est motivé ; la fiche reste consultable.'}</p><label class="field">Motif (obligatoire)<textarea name="motif" required minlength="4"></textarea></label>`;
 if(action==='verifier')body=`<p>La fiche repasse en « à vérifier » : revérifiez la source et les coordonnées avant toute décision.</p><label class="field">Motif (facultatif)<input name="motif" maxlength="500"></label>`;
 if(action==='programmer')body=`<p>Aucun envoi automatique : la date prépare votre action manuelle.</p><label class="field">Date prévue<input type="date" name="date_prevue" required></label><label class="field">Canal<select name="canal"><option value="email">Email</option><option value="whatsapp">WhatsApp</option><option value="telephone">Téléphone</option></select></label>`;
 if(action==='envoyer_maintenant')body=`<p><strong>Aucun envoi automatique.</strong> Cette action enregistre votre envoi manuel et affiche les liens WhatsApp / email à utiliser. Les plafonds et refus sont vérifiés.</p><label class="field">Prénom / service signataire<input name="prenom" required maxlength="100" value="${esc(localStorage.getItem('yallah-prenom')||'')}"></label><label class="field">Canal<select name="canal"><option value="email">Email</option><option value="whatsapp">WhatsApp</option><option value="telephone">Téléphone</option></select></label><label><input type="checkbox" name="confirm" required> Je confirme l’envoi de ce message à ce contact.</label>`;
 modal(modalHead(heads[action]||action)+`<form id="findingform" data-fid="${f.id}" data-faction="${action}">${body}<div class="error" id="findingerror"></div><button class="primary">Confirmer</button></form>`);
}
function resultModal(result,f){
 if(result.lien_whatsapp||result.lien_email)modal(modalHead('Envoi enregistré')+`<p>${esc(result.message||'')}</p><div class="actions">${result.lien_whatsapp?`<a class="button primary" target="_blank" rel="noopener noreferrer" href="${safeUrl(result.lien_whatsapp)}">Ouvrir WhatsApp ↗</a>`:''}${result.lien_email?`<a class="button" href="${safeUrl(result.lien_email)}">Préparer l’email ↗</a>`:''}</div><p class="note">L’application n’envoie rien : utilisez ces liens pour envoyer vous-même, puis notez la réponse dans Conversations.</p>`);
 else toast('Décision enregistrée');
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('button');if(!b)return;
 try{
  if(b.dataset.prospector){
   const a=b.dataset.prospector;
   if(a==='refresh'){await loadProspector();renderProspectorContent();toast('Données actualisées')}
   else if(a==='run_cycle'){toast('Recherche en cours…');const r=await post('/api/prospector',{action:'run_cycle'});await loadProspector();renderProspectorContent();toast(`Cycle terminé : ${r.resume?.inseres??0} nouvelle(s) fiche(s), ${r.resume?.doublons??0} doublon(s) évité(s)`)}
   else if(a==='digest_build'){await prospectorPost({action:'digest_build'});toast('Rapport du jour généré')}
   else if(a==='digest_send'){const r=await post('/api/prospector',{action:'digest_send'});await loadProspector();renderProspectorContent();toast('Rapport expédié : email '+r.livraison?.email+' · WhatsApp '+r.livraison?.whatsapp)}
   return;
  }
  if(b.dataset.autopilot){
   if(b.dataset.autopilot==='off'){await prospectorPost({action:'autopilot',actif:false});toast('Auto-pilot coupé')}
   else{
    const preuve=prompt('Référence de validation du cadre applicable (obligatoire pour activer l’Auto-pilot) :');
    if(!preuve)return;
    await prospectorPost({action:'autopilot',actif:true,preuve});toast('Auto-pilot activé — plafonds stricts appliqués');
   }
   return;
  }
  if(b.dataset.finding&&b.dataset.faction){
   const f=(prospectorData.findings||[]).find(x=>x.id===Number(b.dataset.finding));
   if(f)findingModal(f,b.dataset.faction);
   return;
  }
 }catch(err){const box=$('#findingerror');if(box)box.textContent=err.message;else toast(err.message)}
});
document.addEventListener('submit',async e=>{
 const f=e.target;if(f.id!=='findingform')return;
 e.preventDefault();
 const v=new FormData(f),action=f.dataset.faction,fid=Number(f.dataset.fid);
 try{
  const body={action:'decision',decision:action,finding_id:fid};
  for(const [k,val] of v.entries())body[k]=val;
  if(v.get('confirm')==='on')body.confirm=true;
  const result=await post('/api/prospector',body);
  $('#dialog').close();
  await loadProspector();renderProspectorContent();
  if(action==='envoyer_maintenant')resultModal(result||{});
  else toast('Décision enregistrée');
 }catch(err){const box=$('#findingerror');if(box)box.textContent=err.message}
});
