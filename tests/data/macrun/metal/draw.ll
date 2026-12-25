; Shaders for MetalDraw.m in AIR (Apple's shader IR), written by hand for mactowin's tests: the Metal source would be
;
;   struct Corner { float2 at; float2 uv; float4 color; };
;   struct Varying { float4 position [[position]]; float2 uv; float4 color; };
;   vertex Varying place(uint id [[vertex_id]], device const Corner *corners [[buffer(0)]], constant float2 &depth [[buffer(1)]])
;   { return { float4(corners[id].at, depth.x, 1), corners[id].uv, corners[id].color }; }
;   fragment float4 paint(Varying in [[stage_in]]) { return in.color; }
;   fragment float4 picture(Varying in [[stage_in]], texture2d<float> source [[texture(0)]], sampler s [[sampler(0)]])
;   { return source.sample(s, in.uv) * in.color; }
source_filename = "draw.metal"
target datalayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
target triple = "air64-apple-macosx13.0.0"

%Corner = type { <2 x float>, <2 x float>, <4 x float> }
%Varying = type { <4 x float>, <2 x float>, <4 x float> }

define %Varying @place(i32 %id, ptr addrspace(1) %corners, ptr addrspace(2) %depth) {
  %i = zext i32 %id to i64
  %pa = getelementptr inbounds %Corner, ptr addrspace(1) %corners, i64 %i, i32 0
  %pu = getelementptr inbounds %Corner, ptr addrspace(1) %corners, i64 %i, i32 1
  %pc = getelementptr inbounds %Corner, ptr addrspace(1) %corners, i64 %i, i32 2
  %at = load <2 x float>, ptr addrspace(1) %pa, align 8
  %uv = load <2 x float>, ptr addrspace(1) %pu, align 8
  %color = load <4 x float>, ptr addrspace(1) %pc, align 16
  %d = load <2 x float>, ptr addrspace(2) %depth, align 8
  %z = extractelement <2 x float> %d, i64 0
  %p0 = shufflevector <2 x float> %at, <2 x float> <float poison, float 1.000000e+00>, <4 x i32> <i32 0, i32 1, i32 2, i32 3>
  %p1 = insertelement <4 x float> %p0, float %z, i64 2
  %r0 = insertvalue %Varying poison, <4 x float> %p1, 0
  %r1 = insertvalue %Varying %r0, <2 x float> %uv, 1
  %r2 = insertvalue %Varying %r1, <4 x float> %color, 2
  ret %Varying %r2
}

define <4 x float> @paint(<4 x float> %position, <2 x float> %uv, <4 x float> %color) {
  ret <4 x float> %color
}

define <4 x float> @picture(<4 x float> %position, <2 x float> %uv, <4 x float> %color, ptr addrspace(1) %source, ptr addrspace(2) %s) {
  %got = call { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1) %source, ptr addrspace(2) %s, <2 x float> %uv, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0)
  %texel = extractvalue { <4 x float>, i8 } %got, 0
  %out = fmul <4 x float> %texel, %color
  ret <4 x float> %out
}

declare { <4 x float>, i8 } @air.sample_texture_2d.v4f32(ptr addrspace(1), ptr addrspace(2), <2 x float>, i1, <2 x i32>, i1, float, float, i32)

!air.vertex = !{!0}
!air.fragment = !{!1, !2}
!air.version = !{!3}
!air.language_version = !{!4}

!0 = !{ptr @place, !5, !6}
!1 = !{ptr @paint, !7, !8}
!2 = !{ptr @picture, !7, !9}
!3 = !{i32 2, i32 6, i32 0}
!4 = !{!"Metal", i32 3, i32 1, i32 0}
!5 = !{!10, !11, !12}
!6 = !{!13, !14, !15}
!7 = !{!16}
!8 = !{!17, !18, !19}
!9 = !{!17, !18, !19, !20, !21}
!10 = !{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
!11 = !{!"air.vertex_output", !"generated(2uvDv2_f)", !"air.arg_type_name", !"float2", !"air.arg_name", !"uv"}
!12 = !{!"air.vertex_output", !"generated(5colorDv4_f)", !"air.arg_type_name", !"float4", !"air.arg_name", !"color"}
!13 = !{i32 0, !"air.vertex_id", !"air.arg_type_name", !"uint", !"air.arg_name", !"id"}
!14 = !{i32 1, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 32, !"air.arg_type_align_size", i32 16, !"air.arg_type_name", !"Corner", !"air.arg_name", !"corners"}
!15 = !{i32 2, !"air.buffer", !"air.buffer_size", i32 8, !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 8, !"air.arg_type_align_size", i32 8, !"air.arg_type_name", !"float2", !"air.arg_name", !"depth"}
!16 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!17 = !{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4", !"air.arg_name", !"position", !"air.arg_unused"}
!18 = !{i32 1, !"air.fragment_input", !"generated(2uvDv2_f)", !"air.center", !"air.perspective", !"air.arg_type_name", !"float2", !"air.arg_name", !"uv"}
!19 = !{i32 2, !"air.fragment_input", !"generated(5colorDv4_f)", !"air.center", !"air.perspective", !"air.arg_type_name", !"float4", !"air.arg_name", !"color"}
!20 = !{i32 3, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<float, sample>", !"air.arg_name", !"source"}
!21 = !{i32 4, !"air.sampler", !"air.location_index", i32 0, i32 1, !"air.arg_type_name", !"sampler", !"air.arg_name", !"s"}
