# 智答库访问域

该领域描述用户如何进入彼此隔离的企业知识库，以及每个身份在知识库内拥有的权限。

## Language

**User**:
可以认证并访问智答库的人员身份。用户拥有一个平台角色，并可加入多个知识库。
_Avoid_: Account, tenant

**Knowledge Base**:
文档、问答历史与评测数据的隔离单元。一份文档及其全部历史版本只能属于一个知识库。
_Avoid_: Workspace, space, project

**Membership**:
用户与知识库之间的访问关系，包含该用户在知识库内的成员角色。
_Avoid_: Permission row, share

**Platform Role**:
用户在整个平台上的身份级别，仅包含 `admin` 与 `member`。管理员可管理所有知识库和用户。
_Avoid_: Global membership

**Membership Role**:
用户在单个知识库中的权限级别，包含 `owner`、`editor` 与 `viewer`。
_Avoid_: Platform role

**Owner**:
可以读取、编辑、评测并管理知识库成员的成员角色。

**Editor**:
可以读取、上传、更新文档并维护评测集，但不能管理成员的成员角色。

**Viewer**:
只能检索、问答和查看该知识库内容的成员角色。
