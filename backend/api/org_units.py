from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status, Query, Path
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy import or_
from math import ceil
from uuid import UUID
from pydantic import BaseModel, StrictBool

from database import get_db
from models.organizational_unit import OrganizationalUnit as OrgUnitModel
from models.user import User as UserModel
from models.budget import Budget as BudgetModel
from models.user_org_unit import UserOrgUnit as UserOrgUnitModel
from models.group_org_unit import GroupOrgUnit
from models.provisioning import ScimGroup
from core.org_memberships import active_provider_key
from core.provisioning import group_members, security_event
from schema.user_org_unit import UserOrgUnitAssignmentRequest, UserOrgUnitRemoveRequest, UserIdResponsible
from schema.organizational_unit import OrgUnit, OrgUnitCreate, OrgUnitUpdate, OrgUnitList, OrgUnitTree #
from core.security import valid_access_token, get_readable_org_ids, has_role, require_permission

router = APIRouter(
    prefix="/org-units",
    dependencies=[Depends(require_permission("organization.read"))],
    tags=["organizational units"],
    responses={404: {"description": "Not found"}},
)

def org_view(unit, visible_ids):
    data = OrgUnit.model_validate(unit).model_dump()
    names, visited, current = [], set(), unit
    while current and current.id in visible_ids and current.id not in visited:
        visited.add(current.id)
        names.append(current.name)
        current = current.parent
    data["full_path"] = " > ".join(reversed(names))
    if unit.parent_id not in visible_ids:
        data["parent_id"] = None
    return data


def build_org_tree(all_units_in_scope: List[OrgUnitModel], current_parent_id: Optional[int] = None) -> List[Dict[str, Any]]:
    tree = []
    visible_ids = {u.id for u in all_units_in_scope}
    for unit in [u for u in all_units_in_scope if (u.parent_id == current_parent_id
                 or (current_parent_id is None and u.parent_id not in visible_ids))]:
        children_data = build_org_tree(all_units_in_scope, unit.id)
        tree.append({**org_view(unit, visible_ids), "children": children_data})
    return tree

@router.post("/", response_model=OrgUnit, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_permission("organization.manage"))])
def create_org_unit(
    org_unit_data: OrgUnitCreate,
    is_admin: bool = Depends(has_role("admin")),  # Nur Admins können Organisationseinheiten erstellen
    db: Session = Depends(get_db),
):
    if org_unit_data.parent_id: #

        parent = db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_data.parent_id).first() #
        if not parent:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Übergeordnete Organisationseinheit nicht gefunden")

    db_org_unit = OrgUnitModel( #
        name=org_unit_data.name, #
        description=org_unit_data.description, #
        voted=org_unit_data.voted if org_unit_data.voted is not None else False, #
        notes=org_unit_data.notes, #
        parent_id=org_unit_data.parent_id #
    )
    try:
        db.add(db_org_unit)
        db.commit()
        db.refresh(db_org_unit)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Fehler beim Erstellen der Organisationseinheit. Name könnte bereits existieren.")
    return db_org_unit

@router.get("/", response_model=OrgUnitList)
def get_org_units(
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_readable_org_ids),
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    filter_parent_id: Optional[int] = Query(None, description="Filter nach ID der übergeordneten Einheit (innerhalb der zugänglichen). Geben Sie 0 oder lassen Sie es leer für Top-Level-Einheiten innerhalb Ihres Zugriffs."),
    is_archived: Optional[bool] = Query(None, description="Filter nach archivierten Organisationseinheiten"),  # NEU
    search: Optional[str] = Query(None)
):
    if not accessible_org_ids:
        return OrgUnitList(total=0, items=[], page=page, page_size=page_size, pages=0)

    query = db.query(OrgUnitModel).filter(OrgUnitModel.id.in_(accessible_org_ids))

    # NEU: Archivierungsfilter
    if is_archived is not None:
        query = query.filter(OrgUnitModel.is_archived == is_archived)

    if filter_parent_id is not None:
        if filter_parent_id == 0: 
             query = query.filter(OrgUnitModel.parent_id == None)
        elif filter_parent_id not in accessible_org_ids:
             return OrgUnitList(total=0, items=[], page=page, page_size=page_size, pages=0)
        else:
            query = query.filter(OrgUnitModel.parent_id == filter_parent_id)

    if search:
        query = query.filter(
            or_(
                OrgUnitModel.name.ilike(f"%{search}%"),
                OrgUnitModel.description.ilike(f"%{search}%")
            )
        )

    total = query.count()
    skip = (page - 1) * page_size
    org_units = query.order_by(OrgUnitModel.name).offset(skip).limit(page_size).all()

    return OrgUnitList(
        total=total,
        items=[org_view(unit, set(accessible_org_ids)) for unit in org_units],
        page=page,
        page_size=page_size,
        pages=ceil(total / page_size) if total > 0 else 0,
    )


@router.get("/tree", response_model=List[OrgUnitTree])
def get_org_units_tree(
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_readable_org_ids),
    include_archived: bool = Query(False, description="Archivierte Organisationseinheiten einschließen")
):
    """
    Erstellt und gibt den vollständigen Baum aller Organisationseinheiten zurück.
    Der Zugriff ist auf authentifizierte Benutzer beschränkt.
    """
    
    # 1. Alle Organisationseinheiten aus der Datenbank abrufen
    query = db.query(OrgUnitModel).filter(OrgUnitModel.id.in_(accessible_org_ids))
    
    # Archivierte ausschließen (außer explizit gewünscht)
    if not include_archived:
        query = query.filter(OrgUnitModel.is_archived == False)
    
    all_ous_from_db = query.all()

    if not all_ous_from_db:
        return []

    # 2. Den Baum aus der flachen Liste erstellen
    dict_tree = build_org_tree(all_ous_from_db)

    # 3. Das Dictionary in das Pydantic-Modell umwandeln
    def convert_to_orgunittree(nodes: List[Dict[str, Any]]) -> List[OrgUnitTree]:
        result = []
        for node_data in nodes:
            children_data = node_data.pop("children", [])
            
            # Sicherstellen, dass alle erforderlichen Felder vorhanden sind
            org_unit_data = {
                "id": node_data["id"],
                "name": node_data["name"],
                "description": node_data.get("description"),
                "voted": node_data.get("voted", False),
                "notes": node_data.get("notes"),
                "parent_id": node_data.get("parent_id"),
                "full_path": node_data.get("full_path"),
                "is_archived": node_data.get("is_archived", False),  # NEU
                "created_at": node_data["created_at"],
                "updated_at": node_data["updated_at"],
                "children": convert_to_orgunittree(children_data)
            }
            
            current_node = OrgUnitTree(**org_unit_data)
            result.append(current_node)
        return result

    return convert_to_orgunittree(dict_tree)
@router.get("/{org_unit_id}", response_model=OrgUnit)
def get_org_unit(
    org_unit_id: int = Path(..., description="ID der abzurufenden Organisationseinheit"),
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_readable_org_ids)
):
    if org_unit_id not in accessible_org_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Keine Berechtigung für diese Organisationseinheit.")
    
    org_unit = db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_id).first() #
    if not org_unit: 
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organisationseinheit nicht gefunden")
    return org_view(org_unit, set(accessible_org_ids))

@router.put("/{org_unit_id}", response_model=OrgUnit, dependencies=[Depends(require_permission("organization.manage"))])
def update_org_unit(
    org_unit_data: OrgUnitUpdate, # Body Parameter
    org_unit_id: int = Path(..., description="ID der zu aktualisierenden Organisationseinheit"), # Path Parameter
    accessible_org_ids: List[int] = Depends(get_readable_org_ids), # Dependency
    db: Session = Depends(get_db)  # Dependency
):
    if org_unit_id not in accessible_org_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Keine Berechtigung, diese Organisationseinheit zu aktualisieren.")

    # Lock the tree in stable order before reparenting. Two concurrent moves
    # must not each validate against the other's old parent and create a cycle.
    db.query(OrgUnitModel).order_by(OrgUnitModel.id).populate_existing().with_for_update().all()
    org_unit = db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_id).first() #
    if not org_unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organisationseinheit nicht gefunden")

    if org_unit_data.parent_id is not None: #
        if org_unit_data.parent_id == org_unit_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Eine Organisationseinheit kann nicht sich selbst als Elternteil haben")
        
        if org_unit_data.parent_id not in accessible_org_ids: #
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Die neue übergeordnete Organisationseinheit ist nicht zugänglich.")

        ids_in_subtree = []
        def collect_children_ids_recursive(current_parent_id):
            children = [row[0] for row in db.query(OrgUnitModel.id).filter(OrgUnitModel.parent_id == current_parent_id).all()]
            for child_id in children:
                if child_id not in ids_in_subtree:
                    ids_in_subtree.append(child_id)
                    collect_children_ids_recursive(child_id)
        
        collect_children_ids_recursive(org_unit_id)
        if org_unit_data.parent_id in ids_in_subtree: #
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Zyklus in der Hierarchie erkannt: Das neue Elternteil ist ein Nachkomme dieser Einheit.")

    update_data = org_unit_data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(org_unit, key, value)
    
    try:
        db.commit()
        db.refresh(org_unit)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Fehler beim Aktualisieren der Organisationseinheit.")
    return org_unit

@router.delete("/{org_unit_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_permission("organization.manage"))])
def delete_org_unit(
    org_unit_id: int = Path(..., description="ID der zu löschenden Organisationseinheit"),
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_readable_org_ids)
):
    if org_unit_id not in accessible_org_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Keine Berechtigung, diese Organisationseinheit zu löschen.")

    org_unit = db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_id).first() #
    if not org_unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organisationseinheit nicht gefunden")

    if db.query(BudgetModel).filter(BudgetModel.org_unit_id == org_unit_id).first(): #
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Organisationseinheit kann nicht gelöscht werden, da ihr noch Budgets zugewiesen sind.")
    if (db.query(UserOrgUnitModel).filter(UserOrgUnitModel.org_unit_id == org_unit_id).first()
            or db.query(GroupOrgUnit).filter_by(org_unit_id=org_unit_id).first()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Organisationseinheit kann nicht gelöscht werden, da ihr noch Benutzer oder Gruppen zugewiesen sind.")
    
    if db.query(OrgUnitModel).filter_by(parent_id=org_unit_id).first():
        raise HTTPException(409, "Die Organisationseinheit hat noch Untereinheiten.")
    db.delete(org_unit)
    db.commit()
    return None


class GroupAssignmentInput(BaseModel):
    group_id: UUID
    responsible: StrictBool = False


@router.get('/assignment-groups/available', dependencies=[Depends(require_permission('organization.members.manage'))])
def available_groups(search: str = Query('', max_length=100), db: Session = Depends(get_db)):
    groups = db.query(ScimGroup).filter(ScimGroup.provider_key == active_provider_key(db),
        ScimGroup.deleted.is_(False), ScimGroup.display_name.icontains(search, autoescape=True)
        ).order_by(ScimGroup.display_name, ScimGroup.id).limit(25).all()
    return [{'id': group.id, 'name': group.display_name, 'subtitle': 'Über SCIM synchronisierte Gruppe'} for group in groups]


@router.get('/{org_unit_id}/group-assignments')
def group_assignments(org_unit_id: int, db: Session = Depends(get_db),
                      accessible_org_ids: List[int] = Depends(get_readable_org_ids)):
    if org_unit_id not in accessible_org_ids:
        raise HTTPException(403, 'Keine Berechtigung für diese Organisationseinheit.')
    key = active_provider_key(db)
    rows = db.query(GroupOrgUnit, ScimGroup).join(ScimGroup, ScimGroup.id == GroupOrgUnit.group_id
        ).filter(GroupOrgUnit.org_unit_id == org_unit_id).order_by(ScimGroup.display_name, ScimGroup.id).all()
    members = group_members(db, [group.id for _, group in rows], key)
    result = []
    for assignment, group in rows:
        active = not group.deleted and group.provider_key == key
        active_members = {member['user_id'] for member in members[group.id] if member['active']}
        result.append({'group_id': group.id, 'name': group.display_name, 'responsible': assignment.responsible,
                       'active': active, 'member_count': len(active_members), 'members': members[group.id]})
    return result


@router.put('/{org_unit_id}/group-assignments', dependencies=[Depends(require_permission('organization.members.manage'))])
def assign_group(org_unit_id: int, value: GroupAssignmentInput, db: Session = Depends(get_db),
                 claims: dict = Depends(valid_access_token)):
    unit = db.query(OrgUnitModel).filter_by(id=org_unit_id).with_for_update().first()
    if not unit:
        raise HTTPException(404, 'Organisationseinheit nicht gefunden.')
    group = db.query(ScimGroup).filter_by(id=str(value.group_id)).with_for_update().first()
    if not group or group.deleted or group.provider_key != active_provider_key(db):
        raise HTTPException(422, 'Bitte eine aktive Gruppe des aktuellen Anmeldedienstes auswählen.')
    row = db.get(GroupOrgUnit, (group.id, org_unit_id))
    if row is None:
        row = GroupOrgUnit(group_id=group.id, org_unit_id=org_unit_id)
        db.add(row)
    row.responsible = value.responsible
    security_event(db, 'organization.group_assigned', actor_id=claims.get('_user_id'),
        target_id=org_unit_id, provider_key=group.provider_key,
        details={'group_id': group.id, 'responsible': value.responsible})
    db.commit()
    return {'status': 'success'}


@router.delete('/{org_unit_id}/group-assignments/{group_id}', status_code=204,
               dependencies=[Depends(require_permission('organization.members.manage'))])
def remove_group(org_unit_id: int, group_id: UUID, db: Session = Depends(get_db),
                 claims: dict = Depends(valid_access_token)):
    row = db.get(GroupOrgUnit, (str(group_id), org_unit_id))
    if row:
        db.delete(row)
        security_event(db, 'organization.group_removed', actor_id=claims.get('_user_id'),
                       target_id=org_unit_id, details={'group_id': str(group_id)})
        db.commit()
    return None

@router.post("/{org_unit_id}/add-users", status_code=status.HTTP_200_OK, dependencies=[Depends(require_permission("organization.members.manage"))])
def add_users_to_org_unit(
    user_assignments: UserOrgUnitAssignmentRequest, # Body Parameter
    token_data: dict = Depends(valid_access_token),
    org_unit_id: int = Path(..., description="ID der Organisationseinheit, der Benutzer hinzugefügt werden sollen"), # Path Parameter
 #   accessible_org_ids: List[int] = Depends(get_readable_org_ids), # Dependency
    db: Session = Depends(get_db)  # Dependency
):
  #  if org_unit_id not in accessible_org_ids:
  #      raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Keine Berechtigung, Benutzer zu dieser Organisationseinheit hinzuzufügen.")

    target_org_unit = db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_id).first() #
    if not target_org_unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organisationseinheit mit ID {org_unit_id} nicht gefunden.")

    user_ids_from_request = {a.user_id for a in user_assignments.assignments} #
    if user_ids_from_request:
        existing_users = db.query(UserModel.id).filter(UserModel.id.in_(user_ids_from_request)).all() #
        existing_user_ids = {u_id[0] for u_id in existing_users}
        
        missing_user_ids = user_ids_from_request - existing_user_ids
        if missing_user_ids:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Folgende Benutzer-IDs wurden nicht gefunden: {', '.join(map(str, missing_user_ids))}")

    results = []
    for assignment_data in user_assignments.assignments: #
        existing_assignment = db.query(UserOrgUnitModel).filter_by( #
            user_id=assignment_data.user_id, 
            org_unit_id=org_unit_id
        ).first()
        
        if existing_assignment:
            if bool(existing_assignment.valid_from) != bool(assignment_data.valid_from):
                raise HTTPException(409, 'Bitte zuerst die bestehende Zuordnung prüfen und gegebenenfalls entfernen.')
            existing_assignment.valid_from = assignment_data.valid_from
            existing_assignment.valid_until = assignment_data.valid_until
            existing_assignment.responsible = assignment_data.responsible #
            results.append({"user_id": existing_assignment.user_id, "status": "updated", "responsible": existing_assignment.responsible})
        else:
            new_assignment = UserOrgUnitModel( #
                user_id=assignment_data.user_id, 
                org_unit_id=org_unit_id,
                valid_from=assignment_data.valid_from, valid_until=assignment_data.valid_until,
                responsible=assignment_data.responsible #
            )
            db.add(new_assignment)
            results.append({"user_id": new_assignment.user_id, "status": "added", "responsible": new_assignment.responsible})
        if assignment_data.valid_from:
            security_event(db, 'organization.temporary_responsibility', actor_id=token_data.get('_user_id'),
                           target_id=org_unit_id, details={'user_id': assignment_data.user_id,
                           'from': assignment_data.valid_from.isoformat(), 'until': assignment_data.valid_until.isoformat()})
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        detail = "Datenbank Integritätsfehler."
        if hasattr(e, 'orig') and hasattr(e.orig, 'args') and len(e.orig.args) > 1:
             error_code, error_message = e.orig.args
             detail = f"DB Fehler ({error_code}): {error_message}"
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
    return {"status": "success", "message": f"Benutzerzuweisungen für OE ID {org_unit_id} verarbeitet.", "details": results}

@router.post("/{org_unit_id}/remove-users", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_permission("organization.members.manage"))])
def remove_users_from_org_unit(
    request: UserOrgUnitRemoveRequest, # Body Parameter,
    token_data: dict = Depends(valid_access_token),
    org_unit_id: int = Path(..., description="ID der Organisationseinheit"), # Path Parameter
#    accessible_org_ids: List[int] = Depends(get_readable_org_ids), # Dependency
    db: Session = Depends(get_db) # Dependency
):
 #   if org_unit_id not in accessible_org_ids:
 #       raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Keine Berechtigung, Benutzer von dieser Organisationseinheit zu entfernen.")

    target_org_unit = db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_id).first() #
    if not target_org_unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organisationseinheit mit ID {org_unit_id} nicht gefunden.")

    if not request.user_ids: #
        return None 

    db.query(UserOrgUnitModel).filter( #
        UserOrgUnitModel.org_unit_id == org_unit_id,
        UserOrgUnitModel.user_id.in_(request.user_ids) #
    ).delete(synchronize_session=False)
    
    db.commit()
    return None

@router.get("/{org_unit_id}/user-assignments", response_model=List[UserIdResponsible])
def get_user_assignments_in_org_unit(
    org_unit_id: int = Path(..., description="ID der Organisationseinheit"),
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_readable_org_ids)
):
    if org_unit_id not in accessible_org_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Keine Berechtigung für die Benutzerzuweisungen dieser Organisationseinheit.")

    target_org_unit = db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_id).first() #
    if not target_org_unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organisationseinheit mit ID {org_unit_id} nicht gefunden.")

    results = db.query(
        UserOrgUnitModel.user_id, #
        UserOrgUnitModel.responsible, UserOrgUnitModel.valid_from, UserOrgUnitModel.valid_until,
        UserModel.first_name, #
        UserModel.last_name #
    ).join(UserModel, UserModel.id == UserOrgUnitModel.user_id).filter( #
        UserOrgUnitModel.org_unit_id == org_unit_id #
    ).all()

    return [
        UserIdResponsible( #
            user_id=row.user_id,
            responsible=row.responsible, valid_from=row.valid_from, valid_until=row.valid_until,
            first_name=row.first_name,
            last_name=row.last_name
        )
        for row in results
    ]
@router.patch("/{org_unit_id}/archive", response_model=OrgUnit, dependencies=[Depends(require_permission("organization.manage"))])
def archive_org_unit(
    org_unit_id: int = Path(..., description="ID der Organisationseinheit"),
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_readable_org_ids),
    token_data: dict = Depends(valid_access_token)
):
    """
    Archiviert eine Organisationseinheit.
    """
    if org_unit_id not in accessible_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Keine Berechtigung für diese Organisationseinheit.",
        )
    
    org_unit = db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_id).first()
    
    if not org_unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organisationseinheit nicht gefunden")
    
    if org_unit.is_archived:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Organisationseinheit ist bereits archiviert.",
        )
    
    # Prüfen ob Kinder-Organisationseinheiten existieren die noch aktiv sind
    active_children = db.query(OrgUnitModel).filter(
        OrgUnitModel.parent_id == org_unit_id,
        OrgUnitModel.is_archived == False
    ).count()
    
    if active_children > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Organisationseinheit kann nicht archiviert werden, da sie noch {active_children} aktive Untereinheiten hat. Archivieren Sie zuerst alle Untereinheiten.",
        )
    
    # Prüfen ob aktive Budgets existieren
    active_budgets = db.query(BudgetModel).filter(
        BudgetModel.org_unit_id == org_unit_id,
        BudgetModel.is_archived == False
    ).count()
    
    if active_budgets > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Organisationseinheit kann nicht archiviert werden, da sie noch {active_budgets} aktive Budgets hat. Archivieren Sie zuerst alle Budgets.",
        )
    
    try:
        org_unit.is_archived = True
        db.commit()
        db.refresh(org_unit)
        
        return org_unit
        
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unerwarteter Fehler beim Archivieren der Organisationseinheit: {str(e)}",
        )


@router.patch("/{org_unit_id}/reactivate", response_model=OrgUnit, dependencies=[Depends(require_permission("organization.manage"))])
def reactivate_org_unit(
    org_unit_id: int = Path(..., description="ID der Organisationseinheit"),
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_readable_org_ids),
    token_data: dict = Depends(valid_access_token)
):
    """
    Reaktiviert eine archivierte Organisationseinheit.
    """
    if org_unit_id not in accessible_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Keine Berechtigung für diese Organisationseinheit.",
        )
    
    org_unit = db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_id).first()
    
    if not org_unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organisationseinheit nicht gefunden")
    
    if not org_unit.is_archived:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Organisationseinheit ist nicht archiviert und kann daher nicht reaktiviert werden.",
        )
    
    # Prüfen ob die Eltern-Organisationseinheit (falls vorhanden) aktiv ist
    if org_unit.parent_id:
        parent_org_unit = db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit.parent_id).first()
        if parent_org_unit and parent_org_unit.is_archived:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Organisationseinheit kann nicht reaktiviert werden, da die übergeordnete Einheit archiviert ist. Reaktivieren Sie zuerst die übergeordnete Einheit.",
            )
    
    try:
        org_unit.is_archived = False
        db.commit()
        db.refresh(org_unit)
        
        return org_unit
        
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unerwarteter Fehler beim Reaktivieren der Organisationseinheit: {str(e)}",
        )
