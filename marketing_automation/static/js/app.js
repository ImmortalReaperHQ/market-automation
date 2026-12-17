function openEdit(id,name,company,interest,status){
  const modal=document.getElementById('editModal');
  document.getElementById('editForm').action=`/leads/${id}/update`;
  document.getElementById('editName').value=name;
  document.getElementById('editCompany').value=company;
  document.getElementById('editInterest').value=interest;
  document.getElementById('editStatus').value=status;
  modal.classList.add('show');
}
function closeEdit(){document.getElementById('editModal').classList.remove('show');}
document.addEventListener('click',e=>{if(e.target.id==='editModal')closeEdit();});
