module test;
reg a,b;
wire y = a & b;
integer i;
initial begin
  for(i=0;i<4;i=i+1) begin
    {a,b}=i; #1;
    if(y !== (i==3)) $fatal(1,"logic");
  end
  $display("TRUTH_TABLE_OK");
end
endmodule
