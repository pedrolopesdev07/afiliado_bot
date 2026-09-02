const BASE=process.env.NEXT_PUBLIC_API_URL||"http://localhost:8000/api/v1";
export class ApiError extends Error {constructor(message:string,public status:number){super(message);this.name="ApiError"}}
export async function api<T>(path:string,init?:RequestInit):Promise<T>{
 const response=await fetch(`${BASE}${path}`,{...init,credentials:"include",headers:{"Content-Type":"application/json",...init?.headers}});
 if(!response.ok){const body=await response.json().catch(()=>null);throw new ApiError(body?.error?.message||body?.detail||"Não foi possível concluir a operação.",response.status)}
 return response.status===204?undefined as T:response.json();
}
