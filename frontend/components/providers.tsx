"use client";
import {QueryClient,QueryClientProvider} from "@tanstack/react-query";
import {useState} from "react";
import {ApiError} from "@/lib/api";

export function Providers({children}:{children:React.ReactNode}){
 const [client]=useState(()=>new QueryClient({defaultOptions:{
  queries:{retry:(count,error)=>!(error instanceof ApiError&&error.status===401)&&count<2},
  mutations:{retry:false},
 }}));
 return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
