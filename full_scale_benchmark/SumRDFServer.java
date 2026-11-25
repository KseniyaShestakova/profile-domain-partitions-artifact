import java.io.*;
import uk.ac.ox.krr.cardinality.util.Dictionary;
import uk.ac.ox.krr.cardinality.util.Importer;
import uk.ac.ox.krr.cardinality.model.Resource;
import uk.ac.ox.krr.cardinality.summarisation.model.Summary;
import uk.ac.ox.krr.cardinality.summarisation.factory.typed.ComplexTypedSummary;
import uk.ac.ox.krr.cardinality.summarisation.factory.minhash.MinHash;
import uk.ac.ox.krr.cardinality.summarisation.factory.minhash.MinHashConfiguration;
import uk.ac.ox.krr.cardinality.queryanswering.model.SPARQLQuery;
import uk.ac.ox.krr.cardinality.queryanswering.reasoner.Reasoner;
import uk.ac.ox.krr.cardinality.queryanswering.util.Prefixes;

/** Line protocol around the unmodified authors' estimator. */
public class SumRDFServer {
  public static void main(String[] args) throws Exception {
    PrintStream protocol=System.out;
    System.setOut(System.err);
    long start=System.nanoTime();
    Object[] loaded=Importer.readGraph(args[0],"krr-onto");
    Dictionary dictionary=(Dictionary)loaded[0];
    Summary graph=(Summary)loaded[1];
    Summary summary=new ComplexTypedSummary(graph,dictionary).getSummary();
    int target=Integer.parseInt(args[2]);
    if(summary.multiplicity()>target)new MinHash(dictionary,graph,new MinHashConfiguration(target)).update(summary);
    double preprocessing=(System.nanoTime()-start)/1e9;
    try(ObjectOutputStream output=new ObjectOutputStream(new FileOutputStream(args[1]))) {
      summary.writeExternal(output);
      output.writeObject(dictionary.m_IRIsByIndex);
      for(Resource resource:dictionary)resource.writeExternal(output);
    }
    Reasoner reasoner=new Reasoner(summary);Prefixes prefixes=new Prefixes();
    graph=null;loaded=null;
    protocol.println("READY\t"+preprocessing+"\t"+new File(args[1]).length());protocol.flush();
    BufferedReader input=new BufferedReader(new InputStreamReader(System.in));String line;
    while((line=input.readLine())!=null){
      try {
        double estimate=reasoner.answer(new SPARQLQuery(line,dictionary,prefixes));
        protocol.println("RESULT\t"+estimate);
      } catch(Exception error){protocol.println("ERROR\t"+error.toString());}
      protocol.flush();
    }
  }
}
